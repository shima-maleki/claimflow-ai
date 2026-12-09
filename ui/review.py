"""Reviewer screen: submit a claim, inspect the AI recommendation, approve / reject / edit."""
import json
import os
from pathlib import Path

import httpx
import streamlit as st

API = os.getenv("API_URL", "http://localhost:8000")
DECISIONS = ["covered", "partial", "not_covered", "needs_info"]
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
    with st.form("decision"):
        action = st.radio("Action", ["approve", "reject", "edit"], horizontal=True,
                          captions=["Accept the AI decision", "Decline the claim", "Set a different decision"])
        final = st.selectbox("Final decision (for edit)", DECISIONS, key="final")
        note = st.text_input("Note", key="note")
        if st.form_submit_button("Submit decision", type="primary"):
            body = {"action": action, "note": note}
            if action == "edit":
                body["final_decision"] = final
            api("POST", f"/claims/{cid}/decision", json=body)
            st.rerun()
elif claim.get("final"):
    f = claim["final"]
    st.success(f"Closed: {f['decision']} ({f['action']})" + (" · overrode the AI" if f["overridden"] else ""))
    if f["note"]:
        st.caption(f"Note: {f['note']}")
