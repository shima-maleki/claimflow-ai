"""Reviewer screen: submit a claim, inspect the AI recommendation, accept / override / refer."""
import json
import os
from pathlib import Path

import httpx
import streamlit as st

API = os.getenv("API_URL", "http://localhost:8000")
OUTCOMES = ["covered", "partial", "not_covered"]
ICON = {"covered": "🟢", "partial": "🟡", "not_covered": "🔴", "needs_info": "🟠"}

st.set_page_config(page_title="ClaimFlow AI", layout="wide")


def api(method: str, path: str, **kw):
    r = httpx.request(method, f"{API}{path}", timeout=120, **kw)
    r.raise_for_status()
    return r.json()


try:
    queue = api("GET", "/claims", params={"status": "awaiting_review"})
except httpx.HTTPError as e:
    st.error(f"Cannot reach the API at {API}: {e}")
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

    st.selectbox("Load a sample", ["(write your own)"] + list(samples), key="sample", on_change=load_sample)
    text = st.text_area("Claim text", height=180, key="claim_text")
    if st.button("Process claim", type="primary", disabled=not text.strip(), key="process"):
        with st.spinner("Extracting, validating, assessing..."):
            res = api("POST", "/claims", json={"text": text})
        st.session_state["selected"] = res["claim_id"]
        st.rerun()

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
ex, rules, a = claim["extracted"], claim["rules"], claim["assessment"]
st.header(f"Claim {cid[:8]}  ·  {claim['status'].replace('_', ' ')}")

left, right = st.columns(2)
with left:
    st.subheader("Extracted fields")
    st.table({k.replace("_", " "): [v if v is not None else "—"] for k, v in ex.items()})
    if rules["issues"]:
        st.subheader("Rule checks")
        for issue in rules["issues"]:
            st.warning(issue)
    with st.expander("Original claim text"):
        st.text(claim["raw_text"])

with right:
    st.subheader("AI recommendation")
    st.markdown(f"### {ICON.get(a['decision'], '')} {a['decision'].replace('_', ' ').title()}")
    st.progress(a["confidence"], text=f"Confidence {a['confidence']:.0%}")
    if a["confidence"] < 0.7:
        st.error("Low confidence: review carefully.")
    st.write(a["reasoning"])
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
