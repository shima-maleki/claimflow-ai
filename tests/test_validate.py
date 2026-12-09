"""Rules are deterministic, so we can test them exhaustively against all 30 labelled claims."""
from datetime import date
from pathlib import Path

from app.agents.validate import PERIOD_CLAUSE, REPORT_CLAUSE, load_register, validate_claim
from app.schemas.claim import Decision, ExtractedClaim, LabelledClaim, RiskFlag
from tests.test_data import load_claims, policy_clause_ids

REG = load_register()
RULE_FLAGS = {RiskFlag.LATE_REPORTING, RiskFlag.MISSING_DOCUMENTS,
              RiskFlag.INCONSISTENT_DETAILS, RiskFlag.INJECTION_ATTEMPT}


def run(c: LabelledClaim):
    return validate_claim(c.expected, REG, c.raw_text)


def test_rule_clauses_exist_in_policies():
    known = policy_clause_ids()
    assert set(PERIOD_CLAUSE.values()) | set(REPORT_CLAUSE.values()) <= known


def test_rules_never_contradict_the_answer_key():
    for c in load_claims():
        r = run(c)
        if r.decision is not None:
            assert r.decision == c.expected_decision, c.claim_id


def test_rule_flags_match_exactly():
    for c in load_claims():
        got = set(run(c).flags)
        want = set(c.expected_flags) & RULE_FLAGS
        assert got == want, (c.claim_id, got, want)


def test_clean_claims_pass_rules():
    for c in load_claims():
        if c.category in {"covered", "partial"}:
            r = run(c)
            assert r.decision is None and not r.issues, c.claim_id


def test_expired_policy_is_decided_by_rule():
    r = run(next(c for c in load_claims() if c.claim_id == "claim_20"))
    assert r.decision == Decision.NOT_COVERED and r.clauses == ["A-2.4"]


def test_missing_fields_need_info():
    r = validate_claim(ExtractedClaim(claimant_name="X"), REG)
    assert r.decision == Decision.NEEDS_INFO and RiskFlag.MISSING_DOCUMENTS in r.flags
