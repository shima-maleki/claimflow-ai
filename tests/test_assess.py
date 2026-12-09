"""Assessor logic with a fake Claude client (no API calls)."""
from types import SimpleNamespace

import chromadb
import pytest

from app.agents.assess import assess_claim
from app.rag.policy_index import build_index, clauses_for_claim
from app.core.errors import PipelineError
from app.schemas.claim import Citation, Decision, ExtractedClaim, RuleResult


def fake(*payloads):
    it = iter(payloads)
    def create(**kw):
        return SimpleNamespace(content=[SimpleNamespace(type="tool_use", id="t", input=next(it))])
    return SimpleNamespace(messages=SimpleNamespace(create=create))


CLAUSES = [Citation(clause_id="A-1.4", text="Storm, flood and hail damage.", section="What is covered")]


def test_rule_decision_skips_llm():
    rules = RuleResult(issues=["expired"], decision=Decision.NOT_COVERED, clauses=["A-2.4"])
    a = assess_claim(ExtractedClaim(), rules, [], client=None)  # client=None: would crash if used
    assert a.decision == Decision.NOT_COVERED and a.citations[0].clause_id == "A-2.4"


def test_hallucinated_citation_is_rejected_then_retried():
    bad = {"decision": "covered", "reasoning": "x", "cited_clause_ids": ["Z-9.9"], "confidence": 0.9}
    good = {"decision": "covered", "reasoning": "hail", "cited_clause_ids": ["A-1.4"], "confidence": 0.9}
    a = assess_claim(ExtractedClaim(), RuleResult(), CLAUSES, fake(bad, good))
    assert a.citations[0].clause_id == "A-1.4"


def test_gives_up_after_two_bad_answers():
    bad = {"decision": "covered", "reasoning": "x", "cited_clause_ids": [], "confidence": 0.9}
    with pytest.raises(PipelineError) as e:  # a technical failure, not a coverage decision
        assess_claim(ExtractedClaim(), RuleResult(), CLAUSES, fake(bad, bad))
    assert e.value.kind == "invalid_output"


def test_all_exclusions_always_attached():
    col = build_index(chromadb.EphemeralClient())
    ids = {c.clause_id for c in clauses_for_claim(col, "Engine seized on the highway", "A")}
    assert {"A-3.1", "A-3.4", "A-3.7", "A-2.1", "A-2.2"} <= ids
