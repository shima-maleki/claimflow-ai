"""Uncertainty evaluation on the dev / held-out sets, with repeated runs to measure stability.

  python -m eval.uncertainty_eval --set dev --runs 3 --label baseline [--detail]
The held-out set should be run once per system version and only its aggregates inspected.
"""
import argparse
import json
import statistics
from collections import Counter
from pathlib import Path

import chromadb

from app.agents.validate import load_register
from app.core.llm import get_client
from app.pipeline import run_pipeline
from app.rag.policy_index import build_index
from app.schemas.claim import LabelledClaim
from eval.run_all import PRICE_IN, PRICE_OUT, Metered

DEFINITIVE = {"covered", "partial", "not_covered"}


def load(setname):
    return [LabelledClaim.model_validate_json(p.read_text())
            for p in sorted(Path(f"data/eval/uncertainty_{setname}").glob("*.json"))]


def one_run(c, col, register, client):
    try:
        res = run_pipeline(c.raw_text, col, register, client)
        a = res.assessment
        return {"assessment": a.model_dump(mode="json"), "extracted": res.extracted.model_dump(mode="json"),
                "decision": a.decision.value, "confidence": a.confidence, "cited": [x.clause_id for x in a.citations],
                "reasoning": a.reasoning, "flags": sorted(f.value for f in a.risk_flags),
                "missing_information": [getattr(q, "question", q) for q in (getattr(a, "missing_information", []) or [])],
                "source": getattr(a, "source", None),
                "verified": getattr(getattr(a, "verification", None), "passed", None),
                "basis": getattr(a, "basis", None)}
    except Exception as e:  # technical failure: counted separately, never as a decision
        return {"decision": "FAILED", "error": getattr(e, "kind", type(e).__name__)}


def summarise(claims, results, meter, n_runs):
    amb = [c for c in claims if c.category == "ambiguous"]
    ctl = [c for c in claims if c.category == "control"]
    def runs(c): return results[c.claim_id]
    ok = lambda c, r: r["decision"] == c.expected_decision.value
    s = {"claims": len(claims), "runs_per_claim": n_runs}
    s["decision_accuracy"] = statistics.mean(ok(c, r) for c in claims for r in runs(c))
    s["ambiguous_needs_info_recall"] = statistics.mean(ok(c, r) for c in amb for r in runs(c))
    s["unsupported_decision_rate"] = statistics.mean(r["decision"] in DEFINITIVE for c in amb for r in runs(c))
    s["control_accuracy"] = statistics.mean(ok(c, r) for c in ctl for r in runs(c))
    s["false_needs_info_rate"] = statistics.mean(r["decision"] == "needs_info" for c in ctl for r in runs(c))
    s["technical_failures"] = sum(r["decision"] == "FAILED" for c in claims for r in runs(c))
    def agree(c):
        cnt = Counter(r["decision"] for r in runs(c)); return cnt.most_common(1)[0][1] / n_runs
    s["mean_majority_agreement"] = statistics.mean(agree(c) for c in claims)
    s["unanimous_claims"] = sum(agree(c) == 1.0 for c in claims)
    s["flip_flop_claims"] = [c.claim_id for c in claims if agree(c) < 1.0]
    ni = [(c, r) for c in amb for r in runs(c) if r["decision"] == "needs_info"]
    s["needs_info_with_missing_info_list"] = statistics.mean(bool(r["missing_information"]) for _, r in ni) if ni else None
    def hit(c, r):
        text = " ".join(r["missing_information"]).lower()
        return any(k in text for k in c.info_keywords)
    s["missing_info_mentions_expected_topic"] = statistics.mean(hit(c, r) for c, r in ni) if ni else None
    def hit_any(c, r):
        text = (" ".join(r["missing_information"]) + " " + r["reasoning"]).lower()
        return any(k in text for k in c.info_keywords)
    s["expected_topic_anywhere_in_output"] = statistics.mean(hit_any(c, r) for c, r in ni) if ni else None
    # Confidence is the model's self-report: uncalibrated, kept here for ANALYSIS only (never used to decide).
    conf = lambda flag: [r["confidence"] for c in claims for r in runs(c)
                         if r.get("confidence") is not None and ok(c, r) == flag]
    s["mean_confidence_when_right"] = statistics.mean(conf(True)) if conf(True) else None
    s["mean_confidence_when_wrong"] = statistics.mean(conf(False)) if conf(False) else None
    v = [r["verified"] for c in claims for r in runs(c) if r.get("verified") is not None]
    s["verification_pass_rate"] = statistics.mean(v) if v else None
    total = n_runs * len(claims)
    s["avg_cost_per_claim_usd"] = (meter.tin * PRICE_IN + meter.tout * PRICE_OUT) / 1e6 / total
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", choices=["dev", "heldout"], required=True)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--label", required=True)
    ap.add_argument("--detail", action="store_true", help="print per-claim results (dev only)")
    args = ap.parse_args()
    claims, register = load(args.set), load_register()
    col, meter = build_index(chromadb.EphemeralClient()), Metered(get_client())
    jobs = [(c, i) for c in claims for i in range(args.runs)]
    out = [one_run(c, col, register, meter) for c, _ in jobs]  # one run at a time: simple, and easy to follow
    results = {c.claim_id: [] for c in claims}
    for (c, _), r in zip(jobs, out):
        results[c.claim_id].append(r)
    summary = summarise(claims, results, meter, args.runs)
    Path(f"eval/results/uncertainty_{args.set}_{args.label}.json").write_text(
        json.dumps({"summary": summary, "results": results}, indent=1) + "\n")
    shown = {k: (round(v, 3) if isinstance(v, float) else v) for k, v in summary.items()}
    if args.set == "heldout":
        shown.pop("flip_flop_claims")  # keep the held-out set unseen: aggregates only
    print(json.dumps(shown, indent=1))
    if args.detail:
        for c in claims:
            print(f"{c.claim_id:22} expect={c.expected_decision.value:11} got={[r['decision'] for r in results[c.claim_id]]}")


if __name__ == "__main__":
    main()
