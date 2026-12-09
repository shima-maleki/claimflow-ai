"""Run steps 2-5 in order. Step 6 wraps these same functions in a LangGraph workflow."""
from pydantic import BaseModel

from app.agents.assess import assess_claim
from app.agents.extract import extract_claim
from app.agents.validate import validate_claim
from app.rag.policy_index import clauses_for_claim
from app.schemas.claim import Assessment, Citation, ExtractedClaim, RuleResult


class PipelineResult(BaseModel):
    extracted: ExtractedClaim
    rules: RuleResult
    clauses: list[Citation]
    assessment: Assessment


def run_pipeline(raw_text: str, col, register, client) -> PipelineResult:
    extracted = extract_claim(raw_text, client)
    rules = validate_claim(extracted, register, raw_text)
    policy = register.get(extracted.policy_number or "")
    clauses = (clauses_for_claim(col, extracted.incident_description or "", policy.product)
               if policy and rules.decision is None else [])
    assessment = assess_claim(extracted, rules, clauses, client)
    return PipelineResult(extracted=extracted, rules=rules, clauses=clauses, assessment=assessment)
