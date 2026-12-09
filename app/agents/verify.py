"""Deterministic checks on an AI assessment. No LLM and no model-reported score: just code.

What is checked (every check works WITHOUT per-exclusion verdicts, which are deferred):
  * citation roles: a covered/partial decision cites a "What is covered" clause (partial: two clauses),
    a not_covered decision cites an exclusion or a "not covered under this policy" clause
  * a needs_info decision says what is needed (a question or a contradiction)
  * questions are structured: each kind carries the link it needs
  * questions that are PROVABLY redundant (the rules already verified that fact) are removed

What is NOT checked, because it needs the deferred verdict format: that every exclusion was considered,
that a "triggered" exclusion quotes the claim, and that doubt about an exclusion cannot end as `covered`.
A confident-looking `covered` that hides an arguable exclusion therefore cannot be caught here; it is left
to the model and to the human reviewer.
"""
from dataclasses import dataclass

from app.schemas.claim import AssessmentDraft, Citation, Fact, MissingInfo

COVER_SECTION = "What is covered"
NOT_COVERED_SECTION = "Not covered under this policy"
EXCLUSION_SECTIONS = {"Exclusions", NOT_COVERED_SECTION}


@dataclass(frozen=True)
class Issue:
    code: str  # fixed, log-safe
    message: str  # addressed to the model


def verified_facts(facts: list[Fact]) -> list[Fact]:
    """Facts the rules checked AND that hold. Only these can make a question redundant."""
    return [f for f in facts if f.status == "verified" and f.holds is True]


def verified_clause_ids(facts: list[Fact]) -> set[str]:
    return {c for f in verified_facts(facts) for c in f.clause_ids}


def citation_role_issues(decision: str, cited: list[str], sections: dict[str, str | None]) -> list[Issue]:
    """Is each kind of decision backed by the right kind of clause? (shared with the evaluation scripts)"""
    got = {sections.get(c) for c in cited}
    issues = []
    if decision in ("covered", "partial") and COVER_SECTION not in got:
        issues.append(Issue("citation_role_mismatch", f"A {decision} decision must cite a '{COVER_SECTION}' clause."))
    if decision == "partial" and len(set(cited)) < 2:
        issues.append(Issue("citation_role_mismatch",
                            "A partial decision must cite both the clause giving cover and the clause limiting it."))
    if decision == "not_covered" and not (got & EXCLUSION_SECTIONS):
        issues.append(Issue("unsupported_not_covered",
                            "A not_covered decision must cite an exclusion or a 'Not covered under this policy' clause."))
    return issues


def filter_redundant_questions(questions: list[MissingInfo], facts: list[Fact], contradictions: list[str] = ()
                               ) -> tuple[list[MissingInfo], list[MissingInfo]]:
    """Split questions into (kept, dropped). A question is dropped ONLY when it is provably redundant:

      * it is about a rule fact (kind "fact") whose status is verified and holds, or
      * it is an "amount" / "other" question linked to a clause that a verified fact has already settled
        (for example the policy period or the reporting window).
    Nothing is dropped because it merely looks unimportant. Questions about contradictions, exclusions and
    missing, unknown or contradictory facts are always kept.

    SAFEGUARD: if the claim contains ANY contradiction (a contradictory rule fact, or one the model reported),
    nothing is dropped. A "verified" fact was checked against values the claimant stated, and a contradiction
    may mean one of those values is wrong; a question that looks redundant must then still be asked.
    """
    if contradictions or any(f.status == "contradictory" for f in facts):
        return list(questions), []
    ok_keys = {f.key for f in verified_facts(facts)}
    ok_clauses = verified_clause_ids(facts)
    kept, dropped = [], []
    for q in questions:
        redundant = ((q.kind == "fact" and q.fact_key in ok_keys)
                     or (q.kind in ("amount", "other") and q.clause_id in ok_clauses))
        (dropped if redundant else kept).append(q)
    return kept, dropped


def question_issues(draft: AssessmentDraft, sections: dict[str, str | None]) -> list[Issue]:
    issues = []
    if draft.missing_information and draft.decision.value != "needs_info":
        issues.append(Issue("decision_inconsistent",
                            f"You listed questions but decided {draft.decision.value}. If you still need information, "
                            "the decision is needs_info."))
    for q in draft.missing_information:
        if q.kind == "fact" and not q.fact_key:
            issues.append(Issue("question_link_mismatch", "A question of kind 'fact' needs a fact_key."))
        elif q.kind == "exclusion" and sections.get(q.clause_id) not in EXCLUSION_SECTIONS:
            issues.append(Issue("question_link_mismatch", "A question of kind 'exclusion' needs the clause_id of an exclusion clause."))
        elif q.kind == "amount" and not q.clause_id:
            issues.append(Issue("question_link_mismatch", "A question of kind 'amount' needs a clause_id."))
        elif q.kind == "contradiction" and not draft.contradictions:
            issues.append(Issue("question_link_mismatch", "A question of kind 'contradiction' needs a matching entry in contradictions."))
    return issues


def verify_draft(draft: AssessmentDraft, clauses: list[Citation]) -> list[Issue]:
    """Semantic checks. (Malformed output and fabricated references are rejected earlier, as technical failures.)"""
    sections = {c.clause_id: c.section for c in clauses}
    issues = citation_role_issues(draft.decision.value, draft.cited_clause_ids, sections)
    if draft.decision.value == "needs_info" and not (draft.missing_information or draft.contradictions):
        issues.append(Issue("missing_info_required",
                            "needs_info must say what is needed: fill missing_information with concrete questions, "
                            "or contradictions with the conflicting quotes."))
    return issues + question_issues(draft, sections)


def derive_basis(draft: AssessmentDraft, sections: dict[str, str | None]) -> str:
    """Why the decision is what it is, so uncertainty, exclusions and failures are never confused."""
    dec = draft.decision.value
    if dec == "needs_info":
        return "contradictory_information" if draft.contradictions else "insufficient_information"
    if dec == "not_covered":
        cited = {sections.get(c) for c in draft.cited_clause_ids}
        return "exclusion_applies" if "Exclusions" in cited else "no_cover_for_event"
    return "partial_cover" if dec == "partial" else "cover_confirmed"
