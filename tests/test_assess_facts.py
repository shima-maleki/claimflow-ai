"""The assessor with verified facts, structured questions and deterministic checks. A fake model is used:
no API calls, no key. These tests encode the behaviours, not any particular claim's wording."""
import logging
import re
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.agents.assess import assess_claim, render_facts
from app.agents.validate import PERIOD_CLAUSE, REPORT_CLAUSE, load_register, validate_claim
from app.core.errors import PipelineError
from app.schemas.claim import Assessment, Citation, Decision, ExtractedClaim, HumanDecision, RiskFlag

REG = load_register()
INC = date(2026, 5, 20)
COVER = Citation(clause_id="A-1.1", text="Accidental collision damage.", section="What is covered")
COND_LIMIT = Citation(clause_id="A-2.2", text="Maximum payout is $15,000.", section="Conditions")
COND_REPORT = Citation(clause_id="A-2.3", text="Report within 30 days.", section="Conditions")
COND_PERIOD = Citation(clause_id="A-2.4", text="Cover applies only during the policy period.", section="Conditions")
EXCL = Citation(clause_id="A-3.6", text="No cover for hire or reward.", section="Exclusions")
CLAUSES = [COVER, COND_LIMIT, COND_REPORT, COND_PERIOD, EXCL]


def claim_a(**over):
    pol = REG["CMP-1001"]
    base = dict(policy_number=pol.policy_number, vehicle_reg=pol.vehicle_reg, incident_date=INC,
                report_date=INC + timedelta(days=1), claimed_amount=900.0, incident_description="A car hit mine.")
    base.update(over)
    return ExtractedClaim(**base)


def rules_for(claim):
    return validate_claim(claim, REG)


def fake(*payloads):
    it, sent = iter(payloads), []
    def create(**kw):
        sent.append(kw)
        return SimpleNamespace(content=[SimpleNamespace(type="tool_use", id="t", input=next(it))])
    return SimpleNamespace(messages=SimpleNamespace(create=create)), sent


def payload(decision="covered", cited=("A-1.1",), questions=(), contradictions=(), **kw):
    return {"decision": decision, "reasoning": "r", "cited_clause_ids": list(cited), "missing_information": list(questions),
            "contradictions": list(contradictions), **kw}


def q(question="q?", kind="other", **link):
    return {"question": question, "kind": kind, **link}


def run(payloads, claim=None, clauses=CLAUSES):
    claim = claim or claim_a()
    client, sent = fake(*payloads)
    return assess_claim(claim, rules_for(claim), clauses, client), sent


# ---------------- what the model is told ----------------

def test_the_prompt_lists_every_fact_with_status_result_and_clause():
    _, sent = run([payload()])
    user = sent[0]["messages"][0]["content"]
    assert "<verified_facts>" in user
    assert "policy_in_force: VERIFIED (check passed)" in user and "[A-2.4]" in user
    assert "reported_in_time: VERIFIED (check passed)" in user and "[A-2.3]" in user
    assert "A-3.6 [Exclusions]: No cover for hire or reward." in user  # every clause carries its section


def test_a_contradictory_fact_is_marked_as_open_in_the_prompt():
    claim = claim_a(report_date=INC - timedelta(days=2))
    _, sent = run([payload()], claim)
    assert "dates_consistent: CONTRADICTORY" in sent[0]["messages"][0]["content"]
    assert "reported_in_time: UNKNOWN" in sent[0]["messages"][0]["content"]


def test_render_facts_shows_only_what_the_rules_found():
    lines = render_facts(rules_for(claim_a(report_date=None)).facts)
    assert "reported_in_time: UNKNOWN" in "\n".join(lines) and not any("check FAILED" in l for l in lines)


# ---------------- the original defect: questions about facts the rules already verified ----------------

def test_a_question_about_a_verified_fact_never_reaches_the_handler(caplog):
    caplog.set_level(logging.INFO, logger="claimflow")
    good = q("Was the vehicle itself locked?", "exclusion", clause_id="A-3.6")
    noise = q("Please confirm the policy period.", "fact", fact_key="policy_in_force")
    a, sent = run([payload("needs_info", cited=("A-3.6",), questions=[noise, good])])
    assert [x.question for x in a.missing_information] == ["Was the vehicle itself locked?"]
    assert [x.question for x in a.suppressed_questions] == ["Please confirm the policy period."]  # visible, not lost
    assert len(sent) == 1  # no extra model call
    events = [r.fields for r in caplog.records if r.getMessage() == "redundant_questions_dropped"]
    assert events and events[0]["count"] == 1
    assert "policy period" not in " ".join(str(r.fields) + r.getMessage() for r in caplog.records)  # count only, never text


@pytest.mark.parametrize("product", list("ABCDE"))
def test_the_same_holds_for_every_product_whatever_the_wording(product):
    pol = next(r for r in REG.values() if r.product == product)
    claim = claim_a(policy_number=pol.policy_number, vehicle_reg=pol.vehicle_reg)
    sec = {"A": "A-3.6"}.get(product)
    clauses = [Citation(clause_id=f"{product}-1.1", text="cover", section="What is covered"),
               Citation(clause_id=PERIOD_CLAUSE[product], text="period", section="Conditions"),
               Citation(clause_id=REPORT_CLAUSE[product], text="report", section="Conditions"),
               Citation(clause_id=f"{product}-3.1", text="excl", section="Exclusions")]
    questions = [q("When does cover start?", "amount", clause_id=PERIOD_CLAUSE[product]),
                 q("Any delay in reporting?", "other", clause_id=REPORT_CLAUSE[product]),
                 q("Is the policy active?", "fact", fact_key="policy_in_force"),
                 q("Was the driver sober?", "exclusion", clause_id=f"{product}-3.1")]
    a, _ = run([payload("needs_info", cited=(f"{product}-3.1",), questions=questions)], claim, clauses)
    assert [x.question for x in a.missing_information] == ["Was the driver sober?"]
    assert len(a.suppressed_questions) == 3


def test_questions_about_genuine_contradictions_are_preserved():
    claim = claim_a(report_date=INC - timedelta(days=2))
    questions = [q("Which date is correct: the report is dated before the incident?", "fact", fact_key="dates_consistent"),
                 q("Did the accident happen on the 5th or the 9th?", "contradiction")]
    a, _ = run([payload("needs_info", cited=(), questions=questions, contradictions=['"5 May" vs "9 May"'])], claim)
    assert len(a.missing_information) == 2 and a.suppressed_questions == []
    assert a.basis == "contradictory_information"


def test_rule_found_contradictions_are_attached_even_if_the_model_ignores_them():
    claim = claim_a(report_date=INC - timedelta(days=2))
    a, _ = run([payload()], claim)  # the model says covered and mentions nothing
    assert a.decision == Decision.COVERED
    contradictory = [f for f in a.facts if f.status == "contradictory"]
    assert [f.key for f in contradictory] == ["dates_consistent"]  # the handler still sees it


def test_a_question_left_with_nothing_after_filtering_triggers_one_reask():
    noise_only = payload("needs_info", cited=(), questions=[q("period?", "fact", fact_key="policy_in_force")])
    fixed = payload("needs_info", cited=("A-3.6",), questions=[q("Was it paid work?", "exclusion", clause_id="A-3.6")])
    a, sent = run([noise_only, fixed])
    assert len(sent) == 2 and "missing_info_required" not in a.verification.failed_checks
    assert [x.question for x in a.missing_information] == ["Was it paid work?"]
    assert "failed these checks" in str(sent[1]["messages"][-1]["content"])  # the model was told why


def test_the_amount_question_is_kept():
    a, _ = run([payload("needs_info", cited=("A-1.1",), questions=[q("How much of the damage is from before?", "amount", clause_id="A-1.1")])])
    assert len(a.missing_information) == 1


# ---------------- three different outcomes, never confused ----------------

def test_uncertainty_exclusion_and_technical_failure_are_three_different_outcomes():
    uncertain, _ = run([payload("needs_info", cited=("A-3.6",), questions=[q("Paid?", "exclusion", clause_id="A-3.6")])])
    excluded, _ = run([payload("not_covered", cited=("A-3.6",))])
    assert (uncertain.decision, uncertain.basis) == (Decision.NEEDS_INFO, "insufficient_information")
    assert (excluded.decision, excluded.basis) == (Decision.NOT_COVERED, "exclusion_applies")
    for bad in ({"decision": "covered"},                                                    # malformed
                payload(cited=("Z-9.9",)),                                                  # made-up clause
                payload("needs_info", questions=[q("x?", "fact", fact_key="no_such_fact")]),  # made-up fact
                payload(cited=())):                                                         # no citation at all
        client, _ = fake(bad, bad)
        with pytest.raises(PipelineError) as e:  # a technical failure: the claim fails, nothing is decided
            assess_claim(claim_a(), rules_for(claim_a()), CLAUSES, client)
        assert e.value.kind == "invalid_output"


def test_codes_distinguish_which_technical_rejection_happened():
    cases = {"unknown_citation": payload(cited=("Z-9.9",)), "unknown_fact": payload("needs_info", questions=[q("x?", "fact", fact_key="zz")]),
             "missing_citation": payload(cited=()), "validation_error": {"decision": "covered"}}
    for code, bad in cases.items():
        client, _ = fake(bad, bad)
        with pytest.raises(PipelineError) as e:
            assess_claim(claim_a(), rules_for(claim_a()), CLAUSES, client)
        assert e.value.code == code


def test_a_well_formed_answer_that_keeps_failing_verification_falls_back_to_needs_info_for_a_human():
    wrong = payload("covered", cited=("A-2.2",))  # covered, but cites only a condition
    a, sent = run([wrong, wrong])
    assert len(sent) == 2
    assert (a.decision, a.source, a.basis, a.confidence) == (Decision.NEEDS_INFO, "fallback", "verification_failed", None)
    assert RiskFlag.UNSUPPORTED_CONCLUSION in a.risk_flags and a.verification.passed is False
    assert a.verification.failed_checks == ["citation_role_mismatch"]
    assert a.unverified_draft["decision"] == "covered" and a.citations == []
    assert len(a.facts) == 6  # the rule facts are still attached
    assert a.missing_information and "Manual assessment" in a.missing_information[0].question


def test_the_fallback_is_logged_with_check_codes_only(caplog):
    caplog.set_level(logging.INFO, logger="claimflow")
    wrong = payload("covered", cited=("A-2.2",), reasoning="SECRET-REASONING")
    claim = claim_a(incident_description="SECRET-CLAIM-WORDS")
    run([wrong, wrong], claim)
    blob = " ".join(r.getMessage() + str(getattr(r, "fields", "")) for r in caplog.records)
    assert "citation_role_mismatch" in blob and "SECRET" not in blob


# ---------------- who produced it, and confidence ----------------

def test_the_assessment_says_who_produced_it():
    llm, _ = run([payload(confidence=0.9)])
    rules = assess_claim(claim_a(vehicle_reg="ZZ99 ZZZ"), rules_for(claim_a(vehicle_reg="ZZ99 ZZZ")), CLAUSES, None)
    assert (llm.source, llm.confidence) == ("llm", 0.9)
    assert (rules.source, rules.confidence) == ("rules", None)
    assert rules.missing_information and rules.missing_information[0].kind == "fact"


def test_the_model_may_omit_confidence():
    a, _ = run([payload()])
    assert a.source == "llm" and a.confidence is None


@pytest.mark.parametrize("conf", [0.0, 0.01, 0.99, 1.0, None])
def test_confidence_never_changes_whether_an_answer_is_accepted(conf):
    ok, _ = run([payload(confidence=conf)])
    assert ok.decision == Decision.COVERED and ok.verification.passed
    bad, _ = run([payload("covered", cited=("A-2.2",), confidence=conf)] * 2)  # fails on its structure, whatever it claims
    assert bad.source == "fallback"


def test_no_decision_code_reads_confidence():
    root = Path(__file__).resolve().parent.parent / "app"
    for name in ("agents/verify.py", "agents/validate.py"):
        assert "confidence" not in (root / name).read_text(), name
    graph = (root / "agents" / "graph.py").read_text()
    assert len(re.findall(r"confidence", graph)) == 1  # only recorded for the audit record, never routed on
    assert 'a.get("confidence"), a.get("source")' in graph


# ---------------- backward compatibility ----------------

def test_assessments_saved_before_these_fields_existed_still_load():
    legacy = {"decision": "covered", "reasoning": "r", "citations": [{"clause_id": "A-1.1", "text": "t"}],
              "risk_flags": [], "confidence": 0.85}
    a = Assessment.model_validate(legacy)
    assert a.source is None and a.facts == [] and a.missing_information == [] and a.citations[0].section is None
    assert a.confidence == 0.85


def test_recording_a_human_decision_works_without_confidence_or_source():
    from app.agents.review import resolve_decision
    out = resolve_decision(HumanDecision(action="accept", reviewer="ann"), Decision.NEEDS_INFO)
    assert out["ai_confidence"] is None and out["ai_source"] is None and out["outcome"] == "referred"


def test_rule_assessments_work_through_the_whole_workflow_and_api(tmp_path):
    from fastapi.testclient import TestClient
    from app.main import create_app
    from tests.test_failures import Script, build
    expired = claim_a(incident_date=date(2027, 3, 1), report_date=date(2027, 3, 2))
    graph, _ = build(tmp_path, extract=Script(default=expired),
                     assess=lambda c, r, cl: assess_claim(c, r, cl, None))  # the real assessor; rules decide, no model call
    with TestClient(create_app(graph)) as c:
        r = c.post("/claims", json={"text": "x"}).json()
        state = c.get(f"/claims/{r['claim_id']}").json()
        a = state["assessment"]
        assert (a["decision"], a["source"], a["confidence"], a["basis"]) == ("not_covered", "rules", None, "policy_period")
        assert any(e["summary"] == "not_covered (source: rules)" for e in state["audit"])
        done = c.post(f"/claims/{r['claim_id']}/decision", json={"action": "accept", "reviewer": "ann"}).json()
        assert done["ai_source"] == "rules" and done["ai_confidence"] is None


# ================= safeguards (final review) =================
import anthropic
import httpx
from fastapi.testclient import TestClient

from app.main import create_app
from app.schemas.claim import RuleResult
from tests.test_failures import Script, build


def test_with_a_contradiction_in_the_claim_no_question_is_removed():
    """A verified fact was checked against stated values; a contradiction may mean one of them is wrong."""
    claim = claim_a(report_date=INC - timedelta(days=2))   # dates_consistent is CONTRADICTORY
    questions = [q("Confirm the policy period.", "fact", fact_key="policy_in_force"),   # looks redundant, but is asked
                 q("Which date is right?", "fact", fact_key="dates_consistent")]
    a, _ = run([payload("needs_info", cited=(), questions=questions)], claim)
    assert len(a.missing_information) == 2 and a.suppressed_questions == []


def test_a_contradiction_reported_by_the_model_also_switches_the_filter_off():
    questions = [q("Confirm the policy period.", "fact", fact_key="policy_in_force"), q("Which day?", "contradiction")]
    a, _ = run([payload("needs_info", cited=(), questions=questions, contradictions=['"5 May" vs "9 May"'])])
    assert len(a.missing_information) == 2 and a.suppressed_questions == []


def test_removing_a_redundant_question_never_changes_the_models_decision():
    a, sent = run([payload("covered", questions=[q("period?", "fact", fact_key="policy_in_force")])])
    assert a.decision == Decision.COVERED and a.source == "llm" and len(sent) == 1   # the decision is the model's own
    assert [x.question for x in a.suppressed_questions] == ["period?"]                # and the removal is visible


def test_if_only_redundant_questions_remain_twice_a_human_gets_the_claim_not_a_decision():
    noise = payload("needs_info", cited=(), questions=[q("period?", "fact", fact_key="policy_in_force")])
    a, sent = run([noise, noise])
    assert len(sent) == 2
    assert (a.decision, a.source) == (Decision.NEEDS_INFO, "fallback") and a.verification.failed_checks == ["missing_info_required"]


def test_a_citation_from_another_policy_is_a_technical_failure():
    bad = payload(cited=("B-1.1",))  # a real clause id, but not one of the clauses provided for this policy
    client, _ = fake(bad, bad)
    with pytest.raises(PipelineError) as e:
        assess_claim(claim_a(), rules_for(claim_a()), CLAUSES, client)
    assert (e.value.kind, e.value.code) == ("invalid_output", "unknown_citation")


def test_a_verification_failure_followed_by_a_prose_answer_is_a_technical_failure():
    answers = iter([payload("covered", cited=("A-2.2",)), None])  # first fails the role check; then the model answers in prose
    def create(**kw):
        p = next(answers)
        block = SimpleNamespace(type="text", text="I cannot") if p is None else SimpleNamespace(type="tool_use", id="t", input=p)
        return SimpleNamespace(content=[block])
    with pytest.raises(PipelineError) as e:
        assess_claim(claim_a(), rules_for(claim_a()), CLAUSES, SimpleNamespace(messages=SimpleNamespace(create=create)))
    assert e.value.kind == "invalid_output" and e.value.code == "no_tool_call"


@pytest.mark.parametrize("make", [
    lambda r: anthropic.RateLimitError("x", response=httpx.Response(429, request=r), body=None),
    lambda r: anthropic.InternalServerError("x", response=httpx.Response(529, request=r), body=None),
    lambda r: anthropic.APITimeoutError(request=r),
    lambda r: anthropic.AuthenticationError("x", response=httpx.Response(401, request=r), body=None)])
def test_an_api_failure_inside_the_assessor_is_a_technical_failure_never_a_fallback_decision(make):
    req = httpx.Request("POST", "https://api.test")
    def create(**kw):
        raise make(req)
    with pytest.raises(PipelineError) as e:
        assess_claim(claim_a(), rules_for(claim_a()), CLAUSES, SimpleNamespace(messages=SimpleNamespace(create=create)))
    assert e.value.kind.startswith("llm_") and e.value.code is None


def test_rules_saved_without_facts_still_work_and_nothing_is_removed():
    client, sent = fake(payload("needs_info", cited=("A-3.6",), questions=[q("Paid?", "exclusion", clause_id="A-3.6")]))
    a = assess_claim(claim_a(), RuleResult(), CLAUSES, client)
    assert a.decision == Decision.NEEDS_INFO and a.facts == [] and len(a.missing_information) == 1


def test_a_fallback_assessment_still_needs_a_human_and_the_audit_trail_stays_intact(tmp_path):
    wrong = payload("covered", cited=("A-2.2",))
    model, _ = fake(wrong, wrong)
    graph, _ = build(tmp_path, extract=Script(default=claim_a()), retrieve=Script(default=CLAUSES),
                     assess=lambda c, r, cl: assess_claim(c, r, cl, model))
    with TestClient(create_app(graph)) as c:
        r = c.post("/claims", json={"text": "x"}).json()
        cid = r["claim_id"]
        assert r["status"] == "awaiting_review" and r["assessment"]["source"] == "fallback"
        before = c.get(f"/claims/{cid}").json()
        assert "final" not in before                                   # the AI cannot finalise anything
        done = c.post(f"/claims/{cid}/decision", json={"action": "accept", "reviewer": "ann"}).json()
        assert done["ai_source"] == "fallback" and done["outcome"] == "referred"
        after = c.get(f"/claims/{cid}").json()
        assert after["assessment"] == before["assessment"]             # the AI recommendation is preserved
        assert after["audit"][:len(before["audit"])] == before["audit"]
        assert [e["step"] for e in after["audit"]] == ["extract", "validate", "retrieve", "assess", "human_review"]
