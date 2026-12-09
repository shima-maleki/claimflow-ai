"""Deterministic checks on an assessor draft, and the filter for provably redundant questions."""
from datetime import date, timedelta

import pytest

from app.agents.validate import PERIOD_CLAUSE, REPORT_CLAUSE, load_register, validate_claim
from app.agents.verify import (citation_role_issues, derive_basis, filter_redundant_questions, verified_clause_ids,
                               verify_draft)
from app.schemas.claim import AssessmentDraft, Citation, ExtractedClaim, MissingInfo

REG = load_register()
POL = REG["CMP-1001"]
COVER = Citation(clause_id="A-1.1", text="collision", section="What is covered")
COND = Citation(clause_id="A-2.2", text="max payout", section="Conditions")
EXCL = Citation(clause_id="A-3.6", text="hire or reward", section="Exclusions")
NOCOV = Citation(clause_id="B-4.1", text="no collision cover", section="Not covered under this policy")
CLAUSES = [COVER, COND, EXCL, NOCOV]
SECTIONS = {c.clause_id: c.section for c in CLAUSES}


def draft(decision="covered", cited=("A-1.1",), questions=(), contradictions=(), **kw):
    return AssessmentDraft(decision=decision, reasoning="r", cited_clause_ids=list(cited),
                           missing_information=list(questions), contradictions=list(contradictions), **kw)


def codes(d):
    return sorted(i.code for i in verify_draft(d, CLAUSES))


# ---------------- citation roles ----------------

@pytest.mark.parametrize("decision,cited,expected", [
    ("covered", ["A-1.1"], []), ("covered", ["A-1.1", "A-2.2"], []),
    ("covered", ["A-2.2"], ["citation_role_mismatch"]), ("covered", ["A-3.6"], ["citation_role_mismatch"]),
    ("partial", ["A-1.1", "A-2.2"], []), ("partial", ["A-1.1"], ["citation_role_mismatch"]),
    ("partial", ["A-2.2", "A-3.6"], ["citation_role_mismatch"]),
    ("not_covered", ["A-3.6"], []), ("not_covered", ["B-4.1"], []), ("not_covered", ["A-1.1", "A-3.6"], []),
    ("not_covered", ["A-1.1"], ["unsupported_not_covered"]), ("not_covered", ["A-2.2"], ["unsupported_not_covered"]),
    ("needs_info", [], []), ("needs_info", ["A-1.1"], [])])
def test_citation_role_table(decision, cited, expected):
    assert sorted(i.code for i in citation_role_issues(decision, cited, SECTIONS)) == expected


# ---------------- needs_info must say what is needed ----------------

def test_needs_info_must_state_a_question_or_a_contradiction():
    assert codes(draft("needs_info", cited=[])) == ["missing_info_required"]
    q = MissingInfo(question="Was the car locked?", kind="exclusion", clause_id="A-3.6")
    assert codes(draft("needs_info", cited=[], questions=[q])) == []
    assert codes(draft("needs_info", cited=[], contradictions=['"hail" vs "garage"'])) == []


def test_open_questions_cannot_come_with_a_definitive_decision():
    q = MissingInfo(question="Was the car locked?", kind="exclusion", clause_id="A-3.6")
    assert "decision_inconsistent" in codes(draft("covered", questions=[q]))
    assert "decision_inconsistent" in codes(draft("not_covered", cited=["A-3.6"], questions=[q]))


# ---------------- question structure ----------------

@pytest.mark.parametrize("q,expected", [
    (MissingInfo(question="q?", kind="fact", fact_key="policy_in_force"), []),
    (MissingInfo(question="q?", kind="fact"), ["question_link_mismatch"]),
    (MissingInfo(question="q?", kind="exclusion", clause_id="A-3.6"), []),
    (MissingInfo(question="q?", kind="exclusion", clause_id="B-4.1"), []),  # a "not covered under this policy" clause counts
    (MissingInfo(question="q?", kind="exclusion", clause_id="A-1.1"), ["question_link_mismatch"]),  # a cover clause is not an exclusion
    (MissingInfo(question="q?", kind="exclusion"), ["question_link_mismatch"]),
    (MissingInfo(question="q?", kind="amount", clause_id="A-2.2"), []),
    (MissingInfo(question="q?", kind="amount"), ["question_link_mismatch"]),
    (MissingInfo(question="q?", kind="other"), []),  # allowed, shown as a "weak link"
])
def test_question_kinds_must_carry_their_link(q, expected):
    assert codes(draft("needs_info", cited=[], questions=[q], contradictions=[])) == expected


def test_a_contradiction_question_needs_a_listed_contradiction():
    q = MissingInfo(question="Which date is right?", kind="contradiction")
    assert codes(draft("needs_info", cited=[], questions=[q])) == ["question_link_mismatch"]
    assert codes(draft("needs_info", cited=[], questions=[q], contradictions=['"5 May" vs "9 May"'])) == []


# ---------------- the filter: only PROVABLY redundant questions are dropped ----------------

def facts_for(**over):
    inc = date(2026, 5, 20)
    claim = ExtractedClaim(policy_number=POL.policy_number, vehicle_reg=POL.vehicle_reg, incident_date=inc,
                           report_date=inc + timedelta(days=1), claimed_amount=900.0)
    return validate_claim(claim.model_copy(update=over), REG).facts


def split(questions, facts):
    kept, dropped = filter_redundant_questions(questions, facts)
    return [q.question for q in kept], [q.question for q in dropped]


def test_questions_about_verified_facts_are_dropped():
    facts = facts_for()
    qs = [MissingInfo(question="period?", kind="fact", fact_key="policy_in_force"),
          MissingInfo(question="in time?", kind="fact", fact_key="reported_in_time"),
          MissingInfo(question="fields?", kind="fact", fact_key="required_fields_present")]
    assert split(qs, facts) == ([], ["period?", "in time?", "fields?"])


def test_amount_and_other_questions_linked_to_a_settled_clause_are_dropped():
    facts = facts_for()
    qs = [MissingInfo(question="a", kind="amount", clause_id="A-2.4"), MissingInfo(question="b", kind="other", clause_id="A-2.3")]
    assert split(qs, facts) == ([], ["a", "b"])


@pytest.mark.parametrize("q", [
    MissingInfo(question="x", kind="exclusion", clause_id="A-3.6"),                       # an open exclusion
    MissingInfo(question="x", kind="amount", clause_id="A-2.2"),                          # payable amount, not settled by a fact
    MissingInfo(question="x", kind="other"),                                              # weak link: kept, never suppressed
    MissingInfo(question="x", kind="other", clause_id="A-1.1"),                           # valid clause, but not a settled one
    MissingInfo(question="x", kind="contradiction", clause_id="A-2.4"),                   # a contradiction is NEVER dropped,
    MissingInfo(question="x", kind="contradiction", clause_id="A-2.3"),                   # even if it names a verified clause
])
def test_legitimate_questions_are_never_dropped(q):
    assert split([q], facts_for()) == (["x"], [])


def test_questions_about_missing_unknown_or_contradictory_facts_are_kept():
    inc = date(2026, 5, 20)
    for over, key in [(dict(report_date=None), "reported_in_time"),                       # unknown
                      (dict(report_date=inc - timedelta(days=3)), "dates_consistent"),    # contradictory
                      (dict(report_date=inc - timedelta(days=3)), "reported_in_time")]:   # unknown because of the contradiction
        q = MissingInfo(question="x", kind="fact", fact_key=key)
        assert split([q], facts_for(**over)) == (["x"], []), (over, key)


def test_a_verified_fact_whose_check_failed_is_not_treated_as_settled():
    facts = facts_for(report_date=date(2026, 5, 20) + timedelta(days=45))     # verified, holds False
    q = MissingInfo(question="why late?", kind="fact", fact_key="reported_in_time")
    assert split([q], facts) == (["why late?"], [])
    assert REPORT_CLAUSE["A"] not in verified_clause_ids(facts)


@pytest.mark.parametrize("wording", ["Please confirm the policy period.", "Dates of cover?", "xyz", "When did cover start and end?"])
def test_the_filter_does_not_depend_on_the_wording(wording):
    q = MissingInfo(question=wording, kind="fact", fact_key="policy_in_force")
    assert split([q], facts_for()) == ([], [wording])


@pytest.mark.parametrize("product", list("ABCDE"))
def test_the_settled_clauses_are_the_products_own_period_and_reporting_clauses(product):
    pol = next(r for r in REG.values() if r.product == product)
    inc = date(2026, 5, 20)
    claim = ExtractedClaim(policy_number=pol.policy_number, vehicle_reg=pol.vehicle_reg, incident_date=inc,
                           report_date=inc + timedelta(days=1), claimed_amount=1.0)
    assert verified_clause_ids(validate_claim(claim, REG).facts) == {PERIOD_CLAUSE[product], REPORT_CLAUSE[product]}


def test_order_of_the_kept_questions_is_preserved():
    qs = [MissingInfo(question=f"q{i}", kind="exclusion", clause_id="A-3.6") for i in range(4)]
    qs.insert(2, MissingInfo(question="drop me", kind="fact", fact_key="policy_in_force"))
    assert split(qs, facts_for())[0] == ["q0", "q1", "q2", "q3"]


# ---------------- basis ----------------

def test_basis_keeps_uncertainty_exclusion_and_cover_apart():
    assert derive_basis(draft("needs_info", cited=[], contradictions=["a vs b"]), SECTIONS) == "contradictory_information"
    assert derive_basis(draft("needs_info", cited=[], questions=[MissingInfo(question="q")]), SECTIONS) == "insufficient_information"
    assert derive_basis(draft("not_covered", cited=["A-3.6"]), SECTIONS) == "exclusion_applies"
    assert derive_basis(draft("not_covered", cited=["B-4.1"]), SECTIONS) == "no_cover_for_event"
    assert derive_basis(draft("partial", cited=["A-1.1", "A-2.2"]), SECTIONS) == "partial_cover"
    assert derive_basis(draft("covered"), SECTIONS) == "cover_confirmed"


# ---------------- the safeguard: a contradiction anywhere switches the filter off ----------------

def test_nothing_is_removed_when_a_rule_found_a_contradiction():
    facts = facts_for(report_date=date(2026, 5, 20) - timedelta(days=2))        # dates_consistent is contradictory
    q = MissingInfo(question="Confirm the policy period.", kind="fact", fact_key="policy_in_force")  # a verified fact
    assert any(f.status == "contradictory" for f in facts)
    assert split([q], facts) == (["Confirm the policy period."], [])


def test_nothing_is_removed_when_the_model_reported_a_contradiction():
    q = MissingInfo(question="Confirm the policy period.", kind="fact", fact_key="policy_in_force")
    kept, dropped = filter_redundant_questions([q], facts_for(), ['"5 May" vs "9 May"'])
    assert [x.question for x in kept] == ["Confirm the policy period."] and dropped == []
    kept, dropped = filter_redundant_questions([q], facts_for(), [])      # without one, the same question is redundant
    assert kept == [] and len(dropped) == 1
