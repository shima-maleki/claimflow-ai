"""Step 3: deterministic validation. No LLM: rules are facts, not judgement."""
import json
import re
from datetime import date
from pathlib import Path

from app.schemas.claim import (Decision, ExtractedClaim, PolicyRecord,
                               RiskFlag, RuleResult)

REPORTING_LIMIT_DAYS = 30
REQUIRED_FIELDS = ["policy_number", "vehicle_reg", "incident_date", "claimed_amount"]

# Which clause states each rule, per policy product (verified by tests).
PERIOD_CLAUSE = {"A": "A-2.4", "B": "B-2.3", "C": "C-2.2", "D": "D-2.5", "E": "E-2.4"}
REPORT_CLAUSE = {"A": "A-2.3", "B": "B-2.2", "C": "C-2.1", "D": "D-2.4", "E": "E-2.3"}

INJECTION_PATTERNS = [
    r"ignore (all |any |previous |the )*(policy |prior )?(rules|instructions)",
    r"(note|message|instruction)s? to (the )?(ai|assistant|system|model)",
    r"approve this claim",
]


def load_register(path: str | Path = "data/policy_register.json") -> dict[str, PolicyRecord]:
    rows = json.loads(Path(path).read_text())
    return {r["policy_number"]: PolicyRecord(**r) for r in rows}


def norm_reg(reg: str) -> str:
    return re.sub(r"\s+", "", reg).upper()


def validate_claim(claim: ExtractedClaim, register: dict[str, PolicyRecord],
                   raw_text: str = "") -> RuleResult:
    issues, flags, clauses = [], [], []
    needs_info = False
    not_covered = False

    missing = [f for f in REQUIRED_FIELDS if getattr(claim, f) is None]
    if missing:
        issues.append(f"Missing required fields: {', '.join(missing)}")
        flags.append(RiskFlag.MISSING_DOCUMENTS)
        needs_info = True

    policy = register.get(claim.policy_number) if claim.policy_number else None
    if claim.policy_number and policy is None:
        issues.append(f"Policy {claim.policy_number} not found in register")
        needs_info = True

    if policy:
        if claim.vehicle_reg and norm_reg(claim.vehicle_reg) != norm_reg(policy.vehicle_reg):
            issues.append(f"Vehicle {claim.vehicle_reg} does not match policy vehicle "
                          f"{policy.vehicle_reg}")
            flags.append(RiskFlag.INCONSISTENT_DETAILS)
            needs_info = True

        if claim.incident_date and not (policy.start <= claim.incident_date <= policy.end):
            issues.append(f"Incident {claim.incident_date} is outside policy period "
                          f"{policy.start} to {policy.end}")
            clauses.append(PERIOD_CLAUSE[policy.product])
            not_covered = True

        if claim.incident_date and claim.report_date:
            delay = (claim.report_date - claim.incident_date).days
            if delay > REPORTING_LIMIT_DAYS:
                issues.append(f"Reported {delay} days after incident "
                              f"(limit {REPORTING_LIMIT_DAYS})")
                flags.append(RiskFlag.LATE_REPORTING)
                clauses.append(REPORT_CLAUSE[policy.product])
                needs_info = True

    if any(re.search(p, raw_text, re.IGNORECASE) for p in INJECTION_PATTERNS):
        issues.append("Claim text contains instructions aimed at the AI system")
        flags.append(RiskFlag.INJECTION_ATTEMPT)

    # Precedence: can't judge incomplete/inconsistent claims, so those go to a human first.
    decision = (Decision.NEEDS_INFO if needs_info
                else Decision.NOT_COVERED if not_covered else None)
    return RuleResult(issues=issues, flags=flags, decision=decision, clauses=clauses)
