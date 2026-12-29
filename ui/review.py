"""Reviewer screen: submit a claim, inspect the AI recommendation, accept / override / refer."""
import json
import os
import re
import uuid
from pathlib import Path

import httpx
import streamlit as st

API = os.getenv("API_URL", "http://localhost:8000")
OUTCOMES = ["covered", "partial", "not_covered"]
ICON = {"failed": "⚠️", "interrupted": "⚠️", "covered": "🟢", "partial": "🟡", "not_covered": "🔴", "needs_info": "🟠"}

st.set_page_config(page_title="ClaimFlow AI", layout="wide")

# Public-demo mode. Off unless DEMO_BANNER is set, so the normal screen is unchanged.
DEMO_BANNER = os.getenv("DEMO_BANNER", "").strip()
MAX_CLAIM_CHARS = int(os.getenv("MAX_CLAIM_CHARS") or 0) or None  # None: no limit (Streamlit's meaning)
if DEMO_BANNER:
    st.warning(DEMO_BANNER, icon="🧪")


def plain(text) -> str:
    """Show text that came from a claim (or from the model reading a claim) as PLAIN text.

    Streamlit renders Markdown, so a claim containing an image or a link could load a remote picture or show
    a clickable link in the reviewer's browser. Escaping the Markdown, HTML and math characters stops that.
    """
    return re.sub(r"([\\`*_{}\[\]()#+!<>|~$])", r"\\\1", str(text))


def client_ip_header() -> dict:
    """The visitor's address as the hosting proxy saw it (Fly sets Fly-Client-IP), forwarded to the private API
    so it can rate-limit per visitor. Nothing is sent when the header is absent (for example on a laptop)."""
    try:
        ip = st.context.headers.get("Fly-Client-IP")
    except Exception:  # no request context (tests) or an older Streamlit
        return {}
    return {"X-Client-IP": ip} if ip else {}


def api(method: str, path: str, **kw):
    # One random id per browser session. The API ignores it unless session isolation is switched on.
    sid = st.session_state.setdefault("session_id", uuid.uuid4().hex)
    kw["headers"] = {**kw.get("headers", {}), "X-Session-Id": sid, **client_ip_header()}
    r = httpx.request(method, f"{API}{path}", timeout=120, **kw)
    if r.status_code in (500, 503):  # an explicit processing failure is shown on the claim page
        try:
            body = r.json()
        except ValueError:
            body = None
        if isinstance(body, dict) and body.get("status") == "failed":
            return body
    r.raise_for_status()
    return r.json()


try:
    all_claims = api("GET", "/claims")
except httpx.HTTPError as e:
    st.error(f"API error ({API}): {e}")
    st.stop()

# ---------- sidebar: submit + queue
with st.sidebar:
    st.title("ClaimFlow AI")
    st.subheader("Submit a claim")
    samples = {}
    for p in sorted(Path("data/claims").glob("claim_*.json"), key=lambda p: int(p.stem.split("_")[1])):
        d = json.loads(p.read_text())
        samples[f"{d['claim_id']} ({d['category']})"] = d["raw_text"]
    def load_sample():  # a keyed widget ignores `value=` after first render, so set state directly
        st.session_state["claim_text"] = samples.get(st.session_state["sample"], "")

    if DEMO_BANNER:  # the samples are real-model examples; in the scripted demo a keyword picks the answer
        st.caption("Scripted demo: start your text with one of NOISE, DATES, CLEAR, BADROLE, EXPIRED or FAIL. "
                   "Use synthetic text only, never personal data.")
    else:
        st.selectbox("Load a sample", ["(write your own)"] + list(samples), key="sample", on_change=load_sample)
    text = st.text_area("Claim text", height=180, key="claim_text", max_chars=MAX_CLAIM_CHARS)
    if st.button("Process claim", type="primary", disabled=not text.strip(), key="process"):
        with st.spinner("Extracting, validating, assessing..."):
            res = api("POST", "/claims", json={"text": text})
        st.session_state["selected"] = res["claim_id"]
        st.rerun()

    queue = [c for c in all_claims if c["status"] == "awaiting_review"]
    broken = [c for c in all_claims if c["status"] in ("failed", "interrupted")]
    if broken:
        st.subheader(f"Needs attention ({len(broken)})")
        for c in broken:
            if st.button(f"⚠️ Processing {c['status']} · {c['claim_id'][:8]}", key=f"q_{c['claim_id']}", width="stretch"):
                st.session_state["selected"] = c["claim_id"]
    st.subheader(f"Awaiting review ({len(queue)})")
    for c in queue:
        label = f"{ICON.get(c['ai_decision'], '')} {c['claimant'] or 'Unknown'} · {c['policy_number'] or 'no policy'}"
        if st.button(label, key=f"q_{c['claim_id']}", width="stretch"):
            st.session_state["selected"] = c["claim_id"]

# ---------- main: claim detail
cid = st.session_state.get("selected")
if not cid:
    st.info("Submit a claim or pick one from the queue.")
    st.stop()

claim = api("GET", f"/claims/{cid}")
ex, rules, a = claim.get("extracted") or {}, claim.get("rules") or {"issues": []}, claim.get("assessment")
st.header(f"Claim {cid[:8]}  ·  {claim['status'].replace('_', ' ')}")

if claim["status"] in ("failed", "interrupted"):
    f = claim.get("failure") or {"step": "unknown", "kind": "interrupted", "retryable": True,
                                 "message": "Processing was interrupted (for example a server restart)."}
    st.error(f"Processing stopped at step **{f['step']}**: {f['message']} (`{f['kind']}`). "
             "This is a technical failure, **not** a coverage decision. No AI recommendation was produced.")
    st.caption(f"Retries used: {claim.get('retries', 0)}. Completed steps are kept and will not be repeated.")
    if st.button("Retry processing", type="primary", key="retry"):
        try:
            with st.spinner("Resuming..."):
                api("POST", f"/claims/{cid}/retry")
            st.rerun()
        except httpx.HTTPStatusError as e:
            st.error(e.response.json().get("detail", str(e)))

left, right = st.columns(2)
with left:
    st.subheader("Extracted fields")
    if ex:
        st.table({k.replace("_", " "): [v if v is not None else "—"] for k, v in ex.items()})
    else:
        st.caption("Nothing was extracted yet.")
    if rules["issues"]:
        st.subheader("Rule checks")
        for issue in rules["issues"]:
            st.warning(plain(issue))
    facts = (a or {}).get("facts") or rules.get("facts") or []
    for f in facts:  # a contradiction found by the rules is always shown, whatever the AI said
        if f["status"] == "contradictory":
            st.warning(f"Contradiction found by the rules ({f['key']}): {plain(f['detail'])}")
    if facts:
        with st.expander("What the rules checked (source and method)"):
            st.caption("'verified' means the rule ran and has a result. It means checked, not true in the world: "
                       "most inputs are stated by the claimant.")
            st.dataframe([{"fact": f["key"], "status": f["status"],
                           "check": "" if f.get("holds") is None else ("passed" if f["holds"] else "FAILED"),
                           "detail": f.get("detail", ""), "source": f["source"], "method": f["method"]}
                          for f in facts], width="stretch")
    with st.expander("Original claim text"):
        st.text(claim["raw_text"])

with right:
    if a is None:
        st.info("No AI recommendation available.")
    else:
        st.subheader("AI recommendation")
        st.markdown(f"### {ICON.get(a['decision'], '')} {a['decision'].replace('_', ' ').title()}")
        BASIS = {"cover_confirmed": "Cover confirmed", "partial_cover": "Covered in part",
                 "exclusion_applies": "An exclusion applies", "no_cover_for_event": "The event is not covered",
                 "insufficient_information": "Uncertain: information is missing",
                 "contradictory_information": "Uncertain: the claim contradicts itself",
                 "policy_period": "Policy not in force", "verification_failed": "AI answer failed verification"}
        SOURCE = {"rules": "the deterministic rules (no AI)", "llm": "the AI model",
                  "fallback": "the fallback: the AI answer failed verification"}
        if a.get("basis"):
            st.caption(f"Basis: {BASIS.get(a['basis'], a['basis'])}")
        st.caption(f"Produced by: {SOURCE.get(a.get('source'), 'unknown (saved before this was recorded)')}")
        v = a.get("verification")
        if v and not v["passed"]:
            st.error("The AI draft failed automatic verification (" + ", ".join(v["failed_checks"]) +
                     "). It is NOT a recommendation: assess this claim yourself.")
            with st.expander("Rejected AI draft (for transparency only)"):
                st.json(a.get("unverified_draft") or {})
        if a.get("confidence") is not None:
            st.caption(f"Model confidence {a['confidence']:.0%}: self-reported and uncalibrated. "
                       "It is never used to accept, reject or route an answer.")
        st.markdown(plain(a["reasoning"]))
        KIND = {"fact": "rule fact", "exclusion": "exclusion", "contradiction": "contradiction",
                "amount": "amount", "other": "weak link"}
        def qline(q):  # tolerate older records where a question was a plain string
            if isinstance(q, str):
                return f"- {plain(q)}"
            tag = KIND.get(q.get("kind", "other"), "other") + (f", {q['clause_id']}" if q.get("clause_id") else "")
            return f"- {plain(q['question'])} _({tag})_"
        if a.get("missing_information"):
            st.info("**Needed to decide** (uncertainty, not an exclusion). The tag says why each question is asked; "
                    "it does not prove the question is necessary:\n" + "\n".join(qline(q) for q in a["missing_information"]))
        if a.get("contradictions"):
            st.warning("**The claim contradicts itself:**\n" + "\n".join(f"- {plain(x)}" for x in a["contradictions"]))
        if a.get("suppressed_questions"):
            with st.expander(f"Questions not asked ({len(a['suppressed_questions'])}): the rules had already verified the fact"):
                st.markdown("\n".join(qline(q) for q in a["suppressed_questions"]))
        for f in a["risk_flags"]:
            st.warning(f"Risk flag: {f.replace('_', ' ')}")
        st.markdown("**Policy evidence**")
        for c in a["citations"]:
            st.markdown(f"- **{c['clause_id']}**: {c['text']}")
        if not a["citations"]:
            st.caption("No clause cited.")

with st.expander("Audit trail"):
    st.dataframe([{"step": e["step"], "ms": e["ms"], "summary": e["summary"], "at": e["at"]}
                  for e in claim["audit"]], width="stretch")

st.divider()
if claim["status"] == "awaiting_review":
    st.subheader("Your decision")
    ai_outcome = "referred" if a["decision"] == "needs_info" else a["decision"]
    LABELS = {"accept": f"Accept the AI recommendation ({ai_outcome.replace('_', ' ')})",
              "override": "Override: choose a different decision",
              "refer": "Return for further investigation"}
    with st.form("decision"):
        action = st.radio("Action", list(LABELS), format_func=LABELS.get, key="action")
        outcome = st.selectbox("Your decision (override only)", [o for o in OUTCOMES if o != ai_outcome], key="outcome")
        why = st.text_area("Justification (required for override and return; say what is needed)", key="justification")
        reviewer = st.text_input("Your name or ID", key="reviewer")
        if st.form_submit_button("Submit decision", type="primary"):
            body = {"action": action, "reviewer": reviewer, "justification": why}
            if action == "override":
                body["outcome"] = outcome
            try:
                api("POST", f"/claims/{cid}/decision", json=body)
                st.rerun()
            except httpx.HTTPStatusError as e:
                detail = e.response.json().get("detail")
                if isinstance(detail, list):  # validation errors from the API
                    detail = "; ".join(d.get("msg", "invalid input").removeprefix("Value error, ") for d in detail)
                st.error(detail or str(e))
elif claim.get("final"):
    f = claim["final"]
    st.success(f"Closed: {f['outcome'].replace('_', ' ')}  ·  {f['action']} by {f['reviewer']}")
    st.caption(f"AI recommended: {f['ai_decision'].replace('_', ' ')}"
               + ("  ·  human decision differs from the AI" if f["overridden"] else "")
               + f"  ·  {f['decided_at'][:19].replace('T', ' ')} UTC")
    if f["justification"]:
        st.write(f"**Justification:** {f['justification']}")
