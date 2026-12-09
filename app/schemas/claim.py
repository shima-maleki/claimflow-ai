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


class HumanDecision(BaseModel):
    """What the claims handler does with the AI recommendation.

    approve: accept the AI decision. reject: decline the claim.
    edit: the handler sets a different final decision (required) with a note.
    """

    action: Literal["approve", "reject", "edit"]
    final_decision: Decision | None = None
    note: str = ""

    @model_validator(mode="after")
    def edit_needs_decision(self):
        if self.action == "edit" and self.final_decision is None:
            raise ValueError("final_decision is required when action is 'edit'")
        return self
