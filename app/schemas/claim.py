"""Data contracts for ClaimFlow AI.

Every agent step reads and writes these models, so the whole system
agrees on what a claim, a citation and a decision look like.
"""
from datetime import date
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class Decision(str, Enum):
    COVERED = "covered"
    PARTIAL = "partial"
    NOT_COVERED = "not_covered"
    NEEDS_INFO = "needs_info"  # send to a human: data missing or suspicious


class RiskFlag(str, Enum):
    LATE_REPORTING = "late_reporting"
    AMOUNT_ABOVE_TYPICAL = "amount_above_typical"
    MISSING_DOCUMENTS = "missing_documents"
    INCONSISTENT_DETAILS = "inconsistent_details"
    INJECTION_ATTEMPT = "injection_attempt"
    UNSUPPORTED_CONCLUSION = "unsupported_conclusion"  # the AI answer failed verification; a human must assess


class ExtractedClaim(BaseModel):
    """What the extraction step pulls out of a claim document.

    Everything is optional: a real document can omit a field, and we want
    the model to say "not found" (None) instead of guessing.
    """

    policy_number: str | None = None
    claimant_name: str | None = None
    vehicle_reg: str | None = None
    incident_date: date | None = None
    report_date: date | None = None
    incident_description: str | None = None
    claimed_amount: float | None = Field(default=None, ge=0)


class Citation(BaseModel):
    """A policy clause used as evidence for a decision."""

    clause_id: str  # e.g. "A-3.1"
    text: str
    section: str | None = None  # "What is covered", "Conditions", "Exclusions", ... (used for role checks)


FactStatus = Literal["verified", "missing", "contradictory", "unknown"]


class Fact(BaseModel):
    """One thing the deterministic rules checked, or could not check.

    verified       the rule ran on the inputs and has a result (`holds` says whether the check passed).
                   It means CHECKED, not "true in the world": most inputs are stated by the claimant.
    missing        a required input is absent from the claim
    contradictory  two inputs conflict (for example the claim and the policy register)
    unknown        the rule could not run (an input is absent, or the inputs are inconsistent)
    Every fact names where its values come from (`source`) and how it was checked (`method`).
    """

    key: str
    status: FactStatus
    holds: bool | None = None  # set only when status == "verified"
    detail: str = ""
    source: str
    method: str
    clause_ids: list[str] = []  # the policy clauses this fact settles (used to drop redundant questions)


QuestionKind = Literal["fact", "exclusion", "contradiction", "amount", "other"]


class MissingInfo(BaseModel):
    """One question for the claimant, with the reason it is being asked.

    The link EXPLAINS the question; it does not prove the question is necessary.
      fact           about a rule fact that is missing, unknown or contradictory (fact_key)
      exclusion      about an exclusion clause that cannot be ruled in or out (clause_id)
      contradiction  about a contradiction listed in Assessment.contradictions
      amount         about how much is payable (clause_id: a cover or limit clause)
      other          anything else; shown to the handler as a "weak link"
    """

    question: str
    kind: QuestionKind = "other"
    fact_key: str | None = None
    clause_id: str | None = None


class Verification(BaseModel):
    """Result of the deterministic checks on an AI assessment (not the model's own opinion)."""

    passed: bool
    failed_checks: list[str] = []


class Assessment(BaseModel):
    """The recommendation shown to the human reviewer.

    `source` says who produced it: the deterministic rules, the LLM, or the fallback used when an LLM
    answer failed verification. `confidence` is what the MODEL reported about itself: it is optional,
    NOT calibrated, and is never used to accept, reject or route an answer.
    """

    decision: Decision
    reasoning: str
    citations: list[Citation] = []
    risk_flags: list[RiskFlag] = []
    confidence: float | None = Field(default=None, ge=0, le=1)
    source: Literal["rules", "llm", "fallback"] | None = None  # None: saved before this field existed
    basis: str = ""  # why: cover_confirmed, partial_cover, exclusion_applies, no_cover_for_event,
    #                  insufficient_information, contradictory_information, policy_period, verification_failed
    facts: list[Fact] = []  # what the deterministic rules checked (always attached, whatever the model said)
    missing_information: list[MissingInfo] = []
    suppressed_questions: list[MissingInfo] = []  # questions NOT shown because the rules had already verified the fact
    contradictions: list[str] = []  # quoted statements in the claim that cannot both be true (model-reported)
    verification: Verification | None = None
    unverified_draft: dict | None = None  # the AI's rejected answer, kept for transparency


class AssessmentDraft(BaseModel):
    """What the model must return (the `record_assessment` tool input). Checked before it is trusted."""

    decision: Decision
    reasoning: str
    cited_clause_ids: list[str] = []
    missing_information: list[MissingInfo] = []  # required when the decision is needs_info
    contradictions: list[str] = []
    risk_flags: list[RiskFlag] = []
    confidence: float | None = Field(default=None, ge=0, le=1)  # self-reported, informational only


class PolicyRecord(BaseModel):
    """One row of the policy register (who is insured, for what, when)."""

    policy_number: str
    product: str  # which policy document applies, e.g. "A"
    holder: str
    vehicle_reg: str
    start: date
    end: date


class LabelledClaim(BaseModel):
    """A test claim plus the correct answers (our evaluation 'answer key')."""

    claim_id: str
    category: str  # covered | not_covered | partial | edge
    raw_text: str
    expected: ExtractedClaim
    expected_decision: Decision
    expected_clauses: list[str]
    expected_flags: list[RiskFlag] = []
    # Optional fields used by the uncertainty evaluation sets (data/eval/)
    ambiguity_type: str | None = None  # e.g. cost_sharing, contradiction; None = not an ambiguity case
    info_keywords: list[str] = []  # a good missing-information request mentions at least one of these
    rationale: str = ""  # why the answer key says what it says, so a reviewer can audit the label


class RuleResult(BaseModel):
    """Output of the deterministic validation step."""

    issues: list[str] = []
    flags: list[RiskFlag] = []
    decision: Decision | None = None  # set only when a rule settles the claim
    clauses: list[str] = []  # clause ids backing the decision/flags
    facts: list[Fact] = []  # every fact the rules checked, with its source and method
    missing_information: list[MissingInfo] = []  # what to ask the claimant when a rule says needs_info



class FinalOutcome(str, Enum):
    """What happens to the claim after human review (not the same as the AI's Decision)."""

    COVERED = "covered"
    PARTIAL = "partial"
    NOT_COVERED = "not_covered"
    REFERRED = "referred"  # returned for further investigation, no coverage decision yet


def outcome_of(decision: Decision) -> FinalOutcome:
    """The outcome that simply accepting an AI decision produces."""
    return FinalOutcome.REFERRED if decision == Decision.NEEDS_INFO else FinalOutcome(decision.value)


def _meaningful(text: str) -> bool:
    return len(text.strip()) >= 20 and len(text.split()) >= 4


class HumanDecision(BaseModel):
    """What the claims handler does with the AI recommendation.

    accept:   agree with the AI recommendation (no outcome, justification optional).
    override: disagree and choose a different covered/partial/not_covered outcome;
              a meaningful justification is required.
    refer:    return the claim for further investigation; say what is needed.
    """

    action: Literal["accept", "override", "refer"]
    reviewer: str = Field(min_length=1, max_length=80)
    outcome: FinalOutcome | None = None
    justification: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def check_consistency(self):
        if self.action == "override":
            if self.outcome in (None, FinalOutcome.REFERRED):
                raise ValueError("override needs an explicit outcome: covered, partial or not_covered "
                                 "(use action 'refer' to return the claim for investigation)")
        elif self.outcome is not None:
            raise ValueError(f"outcome must not be set when action is '{self.action}'")
        if self.action in ("override", "refer") and not _meaningful(self.justification):
            raise ValueError("a meaningful justification is required (at least 20 characters, 4 words)")
        return self
