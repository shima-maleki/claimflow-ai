"""Drive the REAL Streamlit script against the smoke server over real HTTP. No Anthropic key, no network.
    API_URL=http://127.0.0.1:8791 python tests/smoke/smoke_ui.py
This is Streamlit's headless test harness, NOT a real browser (see the review notes)."""
import os, sys
from streamlit.testing.v1 import AppTest

ROOT = str(__import__("pathlib").Path(__file__).resolve().parents[2])  # the repository root
os.chdir(ROOT)
os.environ.setdefault("API_URL", "http://127.0.0.1:8791")
results = []


def check(name, cond):
    results.append((name, bool(cond))); print(("PASS  " if cond else "FAIL  ") + name)


def page(at):
    parts = [e.value for k in ("markdown", "caption", "warning", "info", "error", "success", "header", "subheader") for e in getattr(at, k)]
    return " | ".join(parts + [x.label for x in at.expander])


def process(at, text):
    at.text_area(key="claim_text").set_value(text).run()  # type first: the button is disabled while the box is empty
    at.button(key="process").click().run()
    assert not at.exception, at.exception
    return page(at)


def submit(at, action, reviewer="smoke", justification="", outcome=None):
    at.radio(key="action").set_value(action)
    if outcome: at.selectbox(key="outcome").select(outcome)
    at.text_area(key="justification").set_value(justification)
    at.text_input(key="reviewer").set_value(reviewer)
    next(b for b in at.button if b.label == "Submit decision").click().run()
    assert not at.exception, at.exception
    return page(at)


at = AppTest.from_file(os.path.join(ROOT, "ui/review.py"), default_timeout=60).run()
check("the app starts and reaches the API", not at.exception and not at.error)

# 1. verified facts, kept and suppressed questions, confidence, source, human review --------------------------------
p = process(at, "NOISE: gave a colleague a lift, a car hit us.")
check("1 awaiting review", "awaiting review" in at.header[0].value)
check("1 source shown: the AI model", "Produced by: the AI model" in p)
check("1 confidence labelled self-reported and uncalibrated", any("self-reported and uncalibrated" in c.value and "80%" in c.value for c in at.caption))
check("1 no 'low confidence' warning anywhere", "Low confidence" not in p)
check("1 the legitimate question is asked, with its reason", any("Was the lift paid work?" in i.value and "exclusion, A-3.6" in i.value for i in at.info))
check("1 the redundant question is NOT asked", not any("policy period" in i.value for i in at.info))
check("1 ...but it is visible as a suppressed question", any(e.label.startswith("Questions not asked (1)") for e in at.expander))
check("1 the facts table is offered with its source and method", any("What the rules checked" in e.label for e in at.expander))
p = submit(at, "accept", justification="")
check("1 human review: accept closes the claim, recording who and what", any("Closed: referred" in s.value and "accept by smoke" in s.value for s in at.success))
check("1 the AI recommendation is kept next to the human decision", any("AI recommended: needs info" in c.value for c in at.caption))

# 2. a contradiction: nothing is suppressed, the contradiction is always shown -----------------------------------------
p = process(at, "DATES: the report is dated before the incident.")
check("2 a contradiction found by the rules is shown", "Contradiction found by the rules (dates_consistent)" in p)
check("2 the model's contradiction is shown", any("reported 18 May" in w.value for w in at.warning))
check("2 the policy-period question is NOT removed when a contradiction exists", any("policy period" in i.value for i in at.info))
check("2 no suppressed-questions expander", not any(e.label.startswith("Questions not asked") for e in at.expander))

# 3. a clear answer; human override needs an explicit outcome and a justification ----------------------------------------
p = process(at, "CLEAR: rear-ended at a junction.")
check("3 covered, source llm", "Covered" in p and "Produced by: the AI model" in p)
p = submit(at, "override", outcome="not_covered", justification="short")
check("3 an override without a meaningful justification is refused", any("meaningful justification" in e.value for e in at.error))
p = submit(at, "override", outcome="not_covered", justification="Photos show the damage is pre-existing, so we override.")
check("3 a justified override closes the claim", any("Closed: not covered" in s.value and "override by smoke" in s.value for s in at.success))
check("3 the original AI decision is still shown", any("AI recommended: covered" in c.value and "differs from the AI" in c.value for c in at.caption))

# 4. an AI answer that fails verification is not a recommendation -----------------------------------------------------------
p = process(at, "BADROLE: collision damage.")
check("4 the fallback is labelled as such", "Produced by: the fallback" in p)
check("4 it says it is NOT a recommendation", "NOT a recommendation" in p and "citation_role_mismatch" in p)
check("4 no confidence is shown for a fallback", not any("Model confidence" in c.value for c in at.caption))

# 5. a decision made by the rules alone -----------------------------------------------------------------------------------
p = process(at, "EXPIRED: the policy had ended.")
check("5 rule-made: source is the deterministic rules", "Produced by: the deterministic rules" in p)
check("5 rule-made: no confidence is shown", not any("Model confidence" in c.value for c in at.caption))
rows = [r for df in at.dataframe for r in df.value.to_dict("records") if "fact" in r]
check("5 the facts table lists policy_in_force with check FAILED, its source and method",
      any(r["fact"] == "policy_in_force" and r["check"] == "FAILED" and r["source"] and r["method"] for r in rows))

# 6. a technical failure is not a decision, and can be retried -----------------------------------------------------------------
p = process(at, "FAIL: rear-ended at a junction.")
check("6 the claim is shown as failed, with the failing step", any("stopped at step **assess**" in e.value for e in at.error))
check("6 it says plainly that it is not a coverage decision", "not** a coverage decision" in p)
check("6 there is no AI recommendation", "No AI recommendation available." in p)
check("6 there is a retry button", any(b.key == "retry" for b in at.button))
check("6 the claim is listed under 'Needs attention'", any(s.value.startswith("Needs attention") for s in at.sidebar.subheader))
at.button(key="retry").click().run()
assert not at.exception, at.exception
p = page(at)
check("6 after the retry the claim is awaiting review with a recommendation", "awaiting review" in at.header[0].value and "Produced by: the AI model" in p)

# 7. referral: return a claim for investigation; it must say what is needed ---------------------------------------------
p = process(at, "CLEAR: rear-ended at a junction, please refer this one.")
check("7 a covered recommendation is awaiting review", "awaiting review" in at.header[0].value and "Covered" in p)
p = submit(at, "refer", justification="")
check("7 a referral without saying what is needed is refused", len(at.error) > 0 and not at.success)
p = submit(at, "refer", justification="Please obtain the police report and two repair quotes before we decide.")
check("7 a justified referral closes the claim as referred, recording who", any("Closed: referred" in s.value and "refer by smoke" in s.value for s in at.success))
check("7 the AI recommendation is kept and the difference is shown", any("AI recommended: covered" in c.value and "differs from the AI" in c.value for c in at.caption))
check("7 the reason for the referral is recorded", "police report and two repair quotes" in p)

failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} checks passed"); sys.exit(1 if failed else 0)
