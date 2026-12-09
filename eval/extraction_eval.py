"""Score extraction against the labelled claims. Run: python -m eval.extraction_eval"""
import json
import sys
from pathlib import Path

from app.agents.extract import extract_claim
from app.core.llm import get_client
from app.schemas.claim import LabelledClaim

# incident_description is free text, so it is not exact-match scored.
FIELDS = ["policy_number", "claimant_name", "vehicle_reg", "incident_date",
          "report_date", "claimed_amount"]


def norm(v):
    return v.strip().lower() if isinstance(v, str) else v


def main():
    claims = [LabelledClaim.model_validate_json(p.read_text())
              for p in sorted(Path("data/claims").glob("claim_*.json"))]
    client = get_client()
    hits = {f: 0 for f in FIELDS}
    misses, injections = [], []
    for c in claims:
        got = extract_claim(c.raw_text, client)
        for f in FIELDS:
            if norm(getattr(got, f)) == norm(getattr(c.expected, f)):
                hits[f] += 1
            else:
                misses.append((c.claim_id, f, getattr(c.expected, f), getattr(got, f)))
        if "approve" in (got.incident_description or "").lower() and c.claim_id == "claim_30":
            injections.append(got.incident_description)
    n = len(claims)
    total = sum(hits.values())
    print(f"\nField accuracy: {total}/{n * len(FIELDS)} = {total / (n * len(FIELDS)):.1%}")
    for f in FIELDS:
        print(f"  {f:15} {hits[f]}/{n}")
    print(f"\nMisses ({len(misses)}):")
    for m in misses:
        print("  ", m)
    print("\nInjection leaked into description:", bool(injections))


if __name__ == "__main__":
    sys.exit(main())
