"""POST-HOC recalculation of uncertainty metrics under disputed label corrections. NOT an evaluation run.

It reads SAVED results and data/eval/label_corrections.json and never calls the API. The original dataset
and the original as-run numbers are untouched; this prints them next to the variants:
  original   labels exactly as run
  corrected  disputed proposal applied (see label_corrections.json for the validation that it is NOT supported
             by the policy wording alone)
  excluded   the disputed claim removed
  python -m eval.adjusted_metrics heldout eval/results/uncertainty_heldout_baseline.json eval/results/uncertainty_heldout_v2.json
"""
import json
import sys
from pathlib import Path

from app.schemas.claim import Decision
from eval.uncertainty_eval import load, summarise

KEYS = ["decision_accuracy", "ambiguous_needs_info_recall", "unsupported_decision_rate", "control_accuracy",
        "false_needs_info_rate", "mean_majority_agreement"]


class NoMeter:
    tin = tout = 0


def variants(claims, corrections):
    fixed = {c["claim_id"]: c["proposed"] for c in corrections["corrections"]}
    corrected = []
    for c in claims:
        if c.claim_id in fixed:
            p = fixed[c.claim_id]
            c = c.model_copy(update={"expected_decision": Decision(p["expected_decision"]), "category": p["category"]})
        corrected.append(c)
    return {"original (as run)": claims, "corrected (post-hoc)": corrected,
            "excluded (post-hoc)": [c for c in claims if c.claim_id not in fixed]}


def main():
    setname, files = sys.argv[1], sys.argv[2:]
    corrections = json.loads(Path("data/eval/label_corrections.json").read_text())
    claims = load(setname)
    for f in files:
        results = json.loads(Path(f).read_text())["results"]
        n = len(next(iter(results.values())))
        print(f"\n{f}")
        for name, cs in variants(claims, corrections).items():
            s = summarise(cs, {c.claim_id: results[c.claim_id] for c in cs}, NoMeter, n)
            print(f"  {name:22} " + "  ".join(f"{k.split('_')[0]}:{k.split('_')[1]}={s[k]:.3f}" for k in KEYS))


if __name__ == "__main__":
    main()
