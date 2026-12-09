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


class Assessment(BaseModel):
    """The recommendation shown to the human reviewer."""

    decision: Decision
    reasoning: str
    citations: list[Citation] = []
    risk_flags: list[RiskFlag] = []
    confidence: float = Field(ge=0, le=1)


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


class RuleResult(BaseModel):
    """Output of the deterministic validation step."""

    issues: list[str] = []
    flags: list[RiskFlag] = []
    decision: Decision | None = None  # set only when a rule settles the claim
    clauses: list[str] = []  # clause ids backing the decision/flags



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
