"""Sanity checks on the synthetic dataset (our evaluation answer key)."""
import json
import re
from collections import Counter
from pathlib import Path

from app.schemas.claim import LabelledClaim, PolicyRecord

DATA = Path(__file__).resolve().parent.parent / "data"


def load_claims():
    return [LabelledClaim.model_validate_json(p.read_text())
            for p in sorted((DATA / "claims").glob("claim_*.json"))]


def policy_clause_ids():
    ids = set()
    for p in (DATA / "policies").glob("policy_*.md"):
        ids |= set(re.findall(r"\*\*([A-E]-\d+\.\d+)\*\*", p.read_text()))
    return ids


def test_forty_claims_with_planned_mix():
    counts = Counter(c.category for c in load_claims())
    assert counts == {"covered": 10, "not_covered": 10, "partial": 5, "edge": 5, "hard": 10}


def test_expected_clauses_exist_in_policies():
    known = policy_clause_ids()
    for c in load_claims():
        assert set(c.expected_clauses) <= known, c.claim_id


def test_only_needs_info_may_lack_a_citation():
    for c in load_claims():
        if c.expected_decision != "needs_info":
            assert c.expected_clauses, c.claim_id


def test_register_matches_claims():
    register = {r["policy_number"]: PolicyRecord(**r)
                for r in json.loads((DATA / "policy_register.json").read_text())}
    for c in load_claims():
        pn = c.expected.policy_number
        if pn:
            assert pn in register, c.claim_id
