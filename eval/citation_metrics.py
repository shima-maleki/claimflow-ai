"""Deterministic citation metrics on SAVED results. No API calls, no LLM judge.

  python -m eval.citation_metrics eval/results/regression_old_concurrent.json --label old_det

Presence   a decision other than needs_info cites at least one clause
Validity   every cited clause exists in the policy of THIS claim (the clause id starts with its product letter)
Roles      the cited clauses are the right kind for the decision (see app/agents/verify.py::citation_role_issues)
Accuracy   citations against the answer key's decisive clauses: recall, and precision (which understates,
           because the key lists only the decisive clauses)
Not measured here, and not available: whether the cited text really SUPPORTS the conclusion (faithfulness).
That needs an independent judge and API budget; it is deferred (see docs/evaluation-status.md).
Rule-made assessments (source "rules") are excluded from the role check: they cite the clause a rule enforced.
Results saved before `source` existed are recognised by the legacy marker `confidence == 1.0`.
"""
import argparse
import json
import statistics
from pathlib import Path

from app.agents.validate import load_register
from app.agents.verify import citation_role_issues
from app.rag.policy_index import clause_citations
from app.schemas.claim import LabelledClaim


def load_gold() -> dict[str, LabelledClaim]:
    gold = {}
    for pattern in ("data/claims/claim_*.json", "data/eval/*/*.json"):
        for p in Path(".").glob(pattern):
            c = LabelledClaim.model_validate_json(p.read_text())
            gold[c.claim_id] = c
    return gold


def collect(paths):
    """Yield (claim_id, decision, cited_ids, is_rule_made) from run_all rows or uncertainty_eval runs."""
    for path in paths:
        data = json.loads(Path(path).read_text())
        rows = data if isinstance(data, list) else [{"claim_id": cid, **r} for cid, rs in data["results"].items() for r in rs]
        for r in rows:
            a = r.get("assessment")
            if a:
                cited = [c["clause_id"] for c in a.get("citations", [])]
                rule = a.get("source") == "rules" or (a.get("source") is None and a.get("confidence") == 1.0)
            elif r.get("cited") is not None and r.get("decision") not in (None, "ERROR", "FAILED"):
                cited, rule = r["cited"], False  # older uncertainty results keep only the cited ids
            else:
                continue
            yield r["claim_id"], r["decision"], cited, rule


def rate(xs):
    xs = [x for x in xs if x is not None]
    return statistics.mean(xs) if xs else None


def compute(items, gold, register, corpus):
    sections = {k: v.section for k, v in corpus.items()}
    rows = []
    for cid, decision, cited, rule in items:
        c = gold[cid]
        pol = register.get(c.expected.policy_number or "")
        key = set(c.expected_clauses)
        rows.append({
            "presence": (bool(cited) if decision != "needs_info" else None),
            "validity": (all(x in corpus and x.startswith(pol.product + "-") for x in cited) if pol and cited else None),
            "roles": (not citation_role_issues(decision, cited, sections) if cited and not rule else None),
            "recall": (len(set(cited) & key) / len(key) if key else None),
            "precision": (len(set(cited) & key) / len(cited) if key and cited else None)})
    return {"assessments": len(rows), **{k: rate(r[k] for r in rows) for k in ("presence", "validity", "roles", "recall", "precision")}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("results", nargs="+")
    ap.add_argument("--label", required=True)
    args = ap.parse_args()
    summary = compute(list(collect(args.results)), load_gold(), load_register(), clause_citations())
    Path(f"eval/results/citation_{args.label}.json").write_text(json.dumps({"summary": summary}, indent=1) + "\n")
    print(json.dumps({k: (round(v, 3) if isinstance(v, float) else v) for k, v in summary.items()}, indent=1))


if __name__ == "__main__":
    main()
