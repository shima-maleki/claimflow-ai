"""Step 3: deterministic validation. No LLM: rules are facts, not judgement."""
import json
import re
from datetime import date
from pathlib import Path

from app.schemas.claim import (Decision, ExtractedClaim, Fact, MissingInfo, PolicyRecord,
                               RiskFlag, RuleResult)

REPORTING_LIMIT_DAYS = 30
REQUIRED_FIELDS = ["policy_number", "vehicle_reg", "incident_date", "claimed_amount"]

# Which clause states each rule, per policy product (verified by tests).
PERIOD_CLAUSE = {"A": "A-2.4", "B": "B-2.3", "C": "C-2.2", "D": "D-2.5", "E": "E-2.4"}
REPORT_CLAUSE = {"A": "A-2.3", "B": "B-2.2", "C": "C-2.1", "D": "D-2.4", "E": "E-2.3"}

# What to ask the claimant when a required field is missing (one question per field).
MISSING_FIELD_QUESTIONS = {
    "policy_number": "What is the policy number?",
    "vehicle_reg": "What is the registration number of the insured vehicle?",
    "incident_date": "On what date did the incident happen?",
    "claimed_amount": "What amount is being claimed? Please supply a repair estimate or invoice.",
}

# Where each fact's values come from, so the source is explicit in the data (and shown to the handler).
SRC_CLAIM = "claim fields (LLM extraction, validated by Pydantic)"
SRC_REGISTER = "claim fields compared with the policy register (data/policy_register.json)"
SRC_DATES = "claimant-stated incident and report dates"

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
    """Run every deterministic check once and return the decision (if a rule settles it) AND the facts.

    A fact is "verified" when its rule ran on the inputs present and produced a result. That means
    CHECKED, not "true in the world": the incident date, for example, is stated by the claimant.
    """
    facts: list[Fact] = []
    issues, flags, clauses, questions = [], [], [], []
    needs_info = False
    not_covered = False

    # 1. required fields -------------------------------------------------------------------------
    missing = [f for f in REQUIRED_FIELDS if getattr(claim, f) is None]
    if missing:
        facts.append(Fact(key="required_fields_present", status="missing", detail=f"missing: {', '.join(missing)}",
                          source=SRC_CLAIM, method="each of REQUIRED_FIELDS is present"))
        issues.append(f"Missing required fields: {', '.join(missing)}")
        flags.append(RiskFlag.MISSING_DOCUMENTS)
        questions += [MissingInfo(question=MISSING_FIELD_QUESTIONS[f], kind="fact", fact_key="required_fields_present")
                      for f in missing]
        needs_info = True
    else:
        facts.append(Fact(key="required_fields_present", status="verified", holds=True,
                          source=SRC_CLAIM, method="each of REQUIRED_FIELDS is present"))

    # 2. policy found in the register ---------------------------------------------------------------
    policy = register.get(claim.policy_number) if claim.policy_number else None
    pf = dict(key="policy_found", source="claim policy number compared with the policy register",
              method="exact lookup in the register")
    if not claim.policy_number:
        facts.append(Fact(status="missing", detail="the claim has no policy number", **pf))
    elif policy is None:
        facts.append(Fact(status="contradictory", detail="the claimed policy number is not in the register", **pf))
        issues.append(f"Policy {claim.policy_number} not found in register")
        questions.append(MissingInfo(question="Please confirm the policy number: it was not found in our records.",
                                     kind="fact", fact_key="policy_found"))
        needs_info = True
    else:
        facts.append(Fact(status="verified", holds=True, **pf))

    # 3. vehicle matches the policy -----------------------------------------------------------------
    vm = dict(key="vehicle_matches_policy", source=SRC_REGISTER, method="equal after removing spaces and upper-casing (norm_reg)")
    if policy is None:
        facts.append(Fact(status="unknown", detail="the policy was not identified", **vm))
    elif not claim.vehicle_reg:
        facts.append(Fact(status="missing", detail="the claim has no vehicle registration", **vm))
    elif norm_reg(claim.vehicle_reg) != norm_reg(policy.vehicle_reg):
        facts.append(Fact(status="contradictory", detail="the claimed registration differs from the policy vehicle", **vm))
        issues.append(f"Vehicle {claim.vehicle_reg} does not match policy vehicle {policy.vehicle_reg}")
        flags.append(RiskFlag.INCONSISTENT_DETAILS)
        questions.append(MissingInfo(
            question="Please confirm the vehicle registration: it differs from the vehicle on the policy.",
            kind="fact", fact_key="vehicle_matches_policy"))
        needs_info = True
    else:
        facts.append(Fact(status="verified", holds=True, **vm))

    # 4. incident inside the policy period ----------------------------------------------------------
    pi = dict(key="policy_in_force", source="claimant-stated incident date compared with the register start and end dates",
              method="start <= incident_date <= end")
    if policy is None:
        facts.append(Fact(status="unknown", detail="the policy was not identified", **pi))
    elif claim.incident_date is None:
        facts.append(Fact(status="missing", detail="the claim has no incident date", **pi))
    else:
        holds = policy.start <= claim.incident_date <= policy.end
        facts.append(Fact(status="verified", holds=holds, clause_ids=[PERIOD_CLAUSE[policy.product]],
                          detail=f"incident {claim.incident_date}, policy period {policy.start} to {policy.end}", **pi))
        if not holds:
            issues.append(f"Incident {claim.incident_date} is outside policy period {policy.start} to {policy.end}")
            clauses.append(PERIOD_CLAUSE[policy.product])
            not_covered = True

    # 5. reported in time ------------------------------------------------------------------------------
    rt = dict(key="reported_in_time", source=SRC_DATES, method=f"0 <= report_date - incident_date <= {REPORTING_LIMIT_DAYS} days")
    if policy is None:
        facts.append(Fact(status="unknown", detail="the policy was not identified", **rt))
    elif claim.incident_date is None or claim.report_date is None:
        facts.append(Fact(status="unknown", detail="an incident or report date is missing",
                          clause_ids=[], **rt))
    elif claim.report_date < claim.incident_date:
        facts.append(Fact(status="unknown", detail="the dates are inconsistent (see dates_consistent)", **rt))
    else:
        delay = (claim.report_date - claim.incident_date).days
        holds = delay <= REPORTING_LIMIT_DAYS
        facts.append(Fact(status="verified", holds=holds, clause_ids=[REPORT_CLAUSE[policy.product]],
                          detail=f"reported {delay} days after the incident (limit {REPORTING_LIMIT_DAYS})", **rt))
        if not holds:
            issues.append(f"Reported {delay} days after incident (limit {REPORTING_LIMIT_DAYS})")
            flags.append(RiskFlag.LATE_REPORTING)
            clauses.append(REPORT_CLAUSE[policy.product])
            questions.append(MissingInfo(
                question=f"Why was the claim reported more than {REPORTING_LIMIT_DAYS} days after the incident?",
                kind="fact", fact_key="reported_in_time", clause_id=REPORT_CLAUSE[policy.product]))
            needs_info = True

    # 6. dates consistent (D2: recorded and shown, never forces a decision) ---------------------------
    dc = dict(key="dates_consistent", source=SRC_DATES, method="report_date is not before incident_date")
    if claim.incident_date is None or claim.report_date is None:
        facts.append(Fact(status="unknown", detail="an incident or report date is missing", **dc))
    elif claim.report_date < claim.incident_date:
        facts.append(Fact(status="contradictory", detail=f"reported {claim.report_date}, before the incident {claim.incident_date}", **dc))
        issues.append("The report date is before the incident date")
    else:
        facts.append(Fact(status="verified", holds=True, **dc))

    if any(re.search(p, raw_text, re.IGNORECASE) for p in INJECTION_PATTERNS):
        issues.append("Claim text contains instructions aimed at the AI system")
        flags.append(RiskFlag.INJECTION_ATTEMPT)

    # Precedence: can't judge incomplete/inconsistent claims, so those go to a human first.
    decision = (Decision.NEEDS_INFO if needs_info
                else Decision.NOT_COVERED if not_covered else None)
    return RuleResult(issues=issues, flags=flags, decision=decision, clauses=clauses, facts=facts,
                      missing_information=questions if decision == Decision.NEEDS_INFO else [])
