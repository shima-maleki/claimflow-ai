"""Facts produced by the deterministic rules: each has a source, a method and a status.
Truth tables run over all five policy products, so nothing depends on one claim's wording."""
from datetime import date, timedelta

import pytest

from app.agents.validate import (PERIOD_CLAUSE, REPORT_CLAUSE, REPORTING_LIMIT_DAYS, load_register,
                                 validate_claim)
from app.schemas.claim import Decision, ExtractedClaim, RuleResult
from tests.test_data import policy_clause_ids

REG = load_register()
POLICY = {p: next(r for r in REG.values() if r.product == p) for p in "ABCDE"}
KEYS = ["required_fields_present", "policy_found", "vehicle_matches_policy", "policy_in_force",
        "reported_in_time", "dates_consistent"]
OK = ("verified", True)
INC = date(2026, 5, 20)


def claim_for(product, **over):
    pol = POLICY[product]
    base = dict(policy_number=pol.policy_number, vehicle_reg=pol.vehicle_reg, incident_date=INC,
                report_date=INC + timedelta(days=1), claimed_amount=1000.0)
    base.update(over)
    return ExtractedClaim(**base)


def facts_of(result: RuleResult) -> dict:
    return {f.key: f for f in result.facts}


def table(**override):
    """Expected (status, holds) for every fact, starting from 'everything verified and passing'."""
    t = {k: OK for k in KEYS}
    t.update(override)
    return t


SCENARIOS = {
    "clean": ({}, table(), None),
    "no_policy_number": (dict(policy_number=None), table(
        required_fields_present=("missing", None), policy_found=("missing", None), vehicle_matches_policy=("unknown", None),
        policy_in_force=("unknown", None), reported_in_time=("unknown", None)), Decision.NEEDS_INFO),
    "unknown_policy": (dict(policy_number="XX-0000"), table(
        policy_found=("contradictory", None), vehicle_matches_policy=("unknown", None),
        policy_in_force=("unknown", None), reported_in_time=("unknown", None)), Decision.NEEDS_INFO),
    "vehicle_mismatch": (dict(vehicle_reg="ZZ99 ZZZ"), table(vehicle_matches_policy=("contradictory", None)), Decision.NEEDS_INFO),
    "no_vehicle": (dict(vehicle_reg=None), table(required_fields_present=("missing", None),
                                                  vehicle_matches_policy=("missing", None)), Decision.NEEDS_INFO),
    "outside_period": (dict(incident_date=date(2027, 3, 1), report_date=date(2027, 3, 2)),
                       table(policy_in_force=("verified", False)), Decision.NOT_COVERED),
    "late_report": (dict(report_date=INC + timedelta(days=REPORTING_LIMIT_DAYS + 1)),
                    table(reported_in_time=("verified", False)), Decision.NEEDS_INFO),
    "report_on_the_limit": (dict(report_date=INC + timedelta(days=REPORTING_LIMIT_DAYS)), table(), None),
    "no_report_date": (dict(report_date=None), table(reported_in_time=("unknown", None), dates_consistent=("unknown", None)), None),
    "no_incident_date": (dict(incident_date=None), table(
        required_fields_present=("missing", None), policy_in_force=("missing", None),
        reported_in_time=("unknown", None), dates_consistent=("unknown", None)), Decision.NEEDS_INFO),
    "report_before_incident": (dict(report_date=INC - timedelta(days=2)), table(
        reported_in_time=("unknown", None), dates_consistent=("contradictory", None)), None),
}


@pytest.mark.parametrize("product", list("ABCDE"))
@pytest.mark.parametrize("name", list(SCENARIOS))
def test_truth_table(product, name):
    over, expected, decision = SCENARIOS[name]
    r = validate_claim(claim_for(product, **over), REG)
    got = {k: (f.status, f.holds) for k, f in facts_of(r).items()}
    assert got == expected, (name, product)
    assert r.decision == decision


@pytest.mark.parametrize("product", list("ABCDE"))
def test_every_fact_names_its_source_and_method_and_its_clauses_exist(product):
    known = policy_clause_ids()
    for name, (over, _, _) in SCENARIOS.items():
        r = validate_claim(claim_for(product, **over), REG)
        assert [f.key for f in r.facts] == KEYS  # always the same six, in the same order
        for f in r.facts:
            assert f.source.strip() and f.method.strip(), (name, f.key)
            assert set(f.clause_ids) <= known and all(c.startswith(product + "-") for c in f.clause_ids)
            assert (f.holds is None) == (f.status != "verified"), "holds is set exactly when the fact is verified"


@pytest.mark.parametrize("product", list("ABCDE"))
def test_the_two_condition_facts_point_at_their_own_clauses(product):
    f = facts_of(validate_claim(claim_for(product), REG))
    assert f["policy_in_force"].clause_ids == [PERIOD_CLAUSE[product]]
    assert f["reported_in_time"].clause_ids == [REPORT_CLAUSE[product]]


def test_a_report_before_the_incident_is_recorded_but_never_forces_a_decision_or_a_flag():
    """Decision D2: record and expose the contradiction; the human decides."""
    r = validate_claim(claim_for("A", report_date=INC - timedelta(days=2)), REG)
    assert r.decision is None and r.flags == [] and r.missing_information == []
    assert any("before the incident" in i for i in r.issues)
    assert facts_of(r)["dates_consistent"].status == "contradictory"


@pytest.mark.parametrize("name", ["no_policy_number", "vehicle_mismatch", "late_report", "unknown_policy", "no_incident_date"])
def test_rule_generated_questions_are_structured_and_tied_to_a_fact(name):
    over, _, decision = SCENARIOS[name]
    r = validate_claim(claim_for("A", **over), REG)
    assert decision == Decision.NEEDS_INFO and r.missing_information
    keys = {f.key for f in r.facts}
    for q in r.missing_information:
        assert q.kind == "fact" and q.fact_key in keys and q.question.strip()


def test_one_question_per_missing_field_and_the_late_report_question_names_its_clause():
    r = validate_claim(ExtractedClaim(claimant_name="x"), REG)
    assert [q.fact_key for q in r.missing_information] == ["required_fields_present"] * 4
    late = validate_claim(claim_for("A", report_date=INC + timedelta(days=45)), REG)
    assert [q.clause_id for q in late.missing_information] == [REPORT_CLAUSE["A"]]


def test_no_questions_unless_a_rule_says_needs_info():
    for name in ("clean", "outside_period", "report_before_incident", "no_report_date"):
        assert validate_claim(claim_for("A", **SCENARIOS[name][0]), REG).missing_information == []


def test_results_saved_before_facts_existed_still_load():
    old = {"issues": [], "flags": [], "decision": None, "clauses": []}
    r = RuleResult.model_validate(old)
    assert r.facts == [] and r.missing_information == []
