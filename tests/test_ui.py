"""Render the real Streamlit reviewer screen with canned API responses. No server, no network, no API key."""
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from streamlit.testing.v1 import AppTest

UI = str(Path(__file__).resolve().parent.parent / "ui" / "review.py")

FACTS = [
    {"key": "policy_in_force", "status": "verified", "holds": True, "detail": "incident 2026-05-20, policy period 2026-01-01 to 2026-12-31",
     "source": "register", "method": "start <= incident_date <= end", "clause_ids": ["A-2.4"]},
    {"key": "dates_consistent", "status": "contradictory", "holds": None, "detail": "reported 2026-05-18, before the incident 2026-05-20",
     "source": "claimant dates", "method": "report not before incident", "clause_ids": []}]
RULES = {"issues": ["The report date is before the incident date"], "flags": [], "decision": None, "clauses": [], "facts": FACTS}


def claim_with(assessment, rules=RULES):
    return {"claim_id": "abc12345", "status": "awaiting_review", "raw_text": "text", "rules": rules,
            "extracted": {"policy_number": "CMP-1001", "claimed_amount": 900.0}, "assessment": assessment,
            "audit": [{"step": "extract", "ms": 5, "summary": "ok", "at": "2026-01-01T00:00:00"}], "retries": 0}


LLM = {"decision": "needs_info", "reasoning": "Cannot tell.", "citations": [{"clause_id": "A-3.6", "text": "t", "section": "Exclusions"}],
       "risk_flags": [], "confidence": 0.8, "source": "llm", "basis": "insufficient_information", "facts": FACTS,
       "missing_information": [{"question": "Was the car locked?", "kind": "exclusion", "clause_id": "A-3.6", "fact_key": None}],
       "suppressed_questions": [{"question": "Please confirm the policy period.", "kind": "fact", "fact_key": "policy_in_force", "clause_id": None}],
       "contradictions": ['"18 May" vs "20 May"'], "verification": {"passed": True, "failed_checks": []}}
RULES_MADE = {"decision": "not_covered", "reasoning": "Outside the period", "citations": [], "risk_flags": [], "confidence": None,
              "source": "rules", "basis": "policy_period", "facts": FACTS, "missing_information": []}
FALLBACK = {"decision": "needs_info", "reasoning": "failed verification", "citations": [], "risk_flags": ["unsupported_conclusion"],
            "confidence": None, "source": "fallback", "basis": "verification_failed", "facts": FACTS,
            "missing_information": [{"question": "Manual assessment required", "kind": "other"}],
            "verification": {"passed": False, "failed_checks": ["citation_role_mismatch"]},
            "unverified_draft": {"decision": "covered"}}
LEGACY = {"decision": "covered", "reasoning": "r", "citations": [{"clause_id": "A-1.1", "text": "t"}], "risk_flags": [], "confidence": 0.85}


def render(monkeypatch, assessment, rules=RULES):
    claim = claim_with(assessment, rules)

    def fake_request(method, url, **kw):
        body = [{"claim_id": "abc12345", "status": "awaiting_review", "claimant": "x", "policy_number": "CMP-1001",
                 "ai_decision": assessment["decision"]}] if url.endswith("/claims") else claim
        return SimpleNamespace(status_code=200, json=lambda: body, raise_for_status=lambda: None)

    monkeypatch.setattr("httpx.request", fake_request)
    at = AppTest.from_file(UI, default_timeout=30)
    at.session_state["selected"] = "abc12345"
    return at.run()


def texts(at):
    return " ".join([c.value for c in at.caption] + [m.value for m in at.markdown] + [w.value for w in at.warning]
                    + [i.value for i in at.info] + [e.value for e in at.error] + [x.label for x in at.expander])


@pytest.mark.parametrize("assessment", [LLM, RULES_MADE, FALLBACK, LEGACY], ids=["llm", "rules", "fallback", "legacy"])
def test_every_kind_of_saved_assessment_renders_without_error(monkeypatch, assessment):
    at = render(monkeypatch, assessment)
    assert not at.exception, at.exception
    assert not any("Low confidence" in t for t in [e.value for e in at.error] + [w.value for w in at.warning])  # the 0.7 warning is gone


def test_confidence_is_labelled_self_reported_and_uncalibrated(monkeypatch):
    at = render(monkeypatch, LLM)
    assert any("self-reported and uncalibrated" in c.value and "80%" in c.value for c in at.caption)
    at = render(monkeypatch, RULES_MADE)  # no confidence caption at all when the model gave none
    assert not any("Model confidence" in c.value for c in at.caption)


def test_the_source_is_shown_and_legacy_records_say_unknown(monkeypatch):
    assert "the AI model" in texts(render(monkeypatch, LLM))
    assert "the deterministic rules" in texts(render(monkeypatch, RULES_MADE))
    assert "the fallback" in texts(render(monkeypatch, FALLBACK))
    assert "unknown (saved before this was recorded)" in texts(render(monkeypatch, LEGACY))


def test_questions_contradictions_and_suppressed_questions_are_visible(monkeypatch):
    t = texts(render(monkeypatch, LLM))
    assert "Was the car locked?" in t and "exclusion, A-3.6" in t           # the question and why it is asked
    assert "does not prove the question is necessary" in t                  # the tag explains, it does not justify
    assert "Questions not asked (1)" in t                                   # nothing is silently hidden
    assert '"18 May" vs "20 May"' in t


def test_a_contradiction_found_by_the_rules_is_always_shown(monkeypatch):
    for a in (LLM, RULES_MADE, FALLBACK, LEGACY):  # whatever the assessment says, even the legacy one with no facts
        assert "Contradiction found by the rules (dates_consistent)" in texts(render(monkeypatch, a))


def test_the_facts_table_is_offered_with_its_sources_and_a_caution(monkeypatch):
    at = render(monkeypatch, LLM)
    assert any("What the rules checked" in e.label for e in at.expander)
    assert any("checked, not true in the world" in c.value for c in at.caption)


def test_a_failed_verification_is_not_presented_as_a_recommendation(monkeypatch):
    t = texts(render(monkeypatch, FALLBACK))
    assert "failed automatic verification" in t and "NOT a recommendation" in t


EVIL = "![pixel](http://evil.example/p.png) [click me](http://evil.example) <img src=x onerror=1> $$1$$ **bold**"


def test_claim_derived_text_is_shown_as_plain_text_never_as_markdown(monkeypatch):
    """A claim (or the model reading it) must not be able to put an image, link, HTML or math in front of a reviewer."""
    a = {**LLM, "reasoning": EVIL, "contradictions": [EVIL],
         "missing_information": [{"question": EVIL, "kind": "other"}],
         "suppressed_questions": [{"question": EVIL, "kind": "fact", "fact_key": "policy_in_force"}]}
    rules = {**RULES, "issues": [EVIL], "facts": [{**FACTS[1], "detail": EVIL}]}
    at = render(monkeypatch, a, rules)
    assert not at.exception, at.exception
    blob = " ".join([m.value for m in at.markdown] + [w.value for w in at.warning] + [i.value for i in at.info])
    for live in ("![pixel](", "](http", "$$1$$", "**bold**"):
        assert live not in blob, f"{live!r} would be rendered as active Markdown"
    assert not re.search(r"(?<!\\)<img", blob), "an unescaped <img> would be rendered as HTML"   # an escaped \\<img is inert text
    assert r"\!\[pixel\]\(http://evil.example/p.png\)" in blob  # shown, but inert
