"""Human review rules. Used by the API (to reject bad input early) and by the graph node."""
from datetime import datetime, timezone

from app.schemas.claim import Decision, FinalOutcome, HumanDecision, outcome_of


def resolve_decision(h: HumanDecision, ai_decision: Decision, ai_confidence: float | None = None,
                     ai_source: str | None = None) -> dict:
    """Turn a human decision into the final record. Raises ValueError if it is inconsistent."""
    ai_outcome = outcome_of(ai_decision)
    outcome = {"accept": ai_outcome, "refer": FinalOutcome.REFERRED, "override": h.outcome}[h.action]
    if h.action == "override" and outcome == ai_outcome:
        raise ValueError(f"override must differ from the AI recommendation ({ai_outcome.value}); "
                         "use action 'accept' to agree")
    return {
        "outcome": outcome.value,
        "action": h.action,
        "reviewer": h.reviewer.strip(),
        "justification": h.justification.strip(),
        "decided_at": datetime.now(timezone.utc).isoformat(),
        "ai_decision": ai_decision.value,  # the original recommendation is always preserved
        "ai_confidence": ai_confidence,  # the model's self-report, kept for analysis only (not calibrated)
        "ai_source": ai_source,  # rules | llm | fallback | None (saved before this field existed)
        "overridden": outcome != ai_outcome,
    }
