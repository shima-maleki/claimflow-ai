"""Score clause retrieval alone (local and free). Run: python -m eval.retrieval_eval [--out FILE]

Metrics at k = 1, 3, 5: recall@k, precision@k, hit rate (at least one right clause) and MRR.
Queries are the labelled incident descriptions, not model-extracted text. The "v2" line is the app's
combined method: it returns about 13 clauses, so its recall is not comparable with recall@5 and its
precision is low by design.
"""
import argparse
from pathlib import Path

import chromadb

from app.agents.validate import PERIOD_CLAUSE, REPORT_CLAUSE, load_register
from app.rag.policy_index import build_index, clauses_for_claim, retrieve
from app.schemas.claim import LabelledClaim
from eval import metrics as M

RULE_CLAUSES = set(PERIOD_CLAUSE.values()) | set(REPORT_CLAUSE.values())


def main(ks=(1, 3, 5)):
    col = build_index(chromadb.EphemeralClient())
    register = load_register()
    claims = [LabelledClaim.model_validate_json(p.read_text())
              for p in sorted(Path("data/claims").glob("claim_*.json"))]
    rows = []
    for c in claims:
        pol = register.get(c.expected.policy_number or "")
        want = set(c.expected_clauses) - RULE_CLAUSES  # rule clauses are not retrieval's job
        if not pol or not want or not c.expected.incident_description:
            continue
        got = [x.clause_id for x in retrieve(col, c.expected.incident_description, pol.product, max(ks))]
        rows.append((c.claim_id, want, got))
    print(f"Claims scored: {len(rows)}")
    for k in ks:
        recall = M.mean(M.recall_at_k(g, w, k) for _, w, g in rows)
        prec = M.mean(M.precision_at_k(g, w, k) for _, w, g in rows)
        hit = sum(bool(w & set(g[:k])) for _, w, g in rows) / len(rows)
        print(f"  k={k}: recall {recall:.0%} | precision {prec:.0%} | at least one right clause {hit:.0%}")
    print(f"  MRR (rank of the first right clause, top {max(ks)}): {M.mean(M.reciprocal_rank(g, w) for _, w, g in rows):.3f}")
    # v2: top-3 coverage clauses + all exclusions/conditions of the product
    v2, v2p = [], []
    for cid, w, _ in rows:
        c = next(x for x in claims if x.claim_id == cid)
        pol = register[c.expected.policy_number]
        got = {x.clause_id for x in clauses_for_claim(col, c.expected.incident_description, pol.product)}
        v2.append((len(w & got) / len(w), len(got)))
        v2p.append(len(w & got) / len(got))
    print(f"\nv2 (3 coverage + all exclusions/conditions): recall {sum(r for r, _ in v2) / len(v2):.0%}, "
          f"avg {sum(n for _, n in v2) / len(v2):.1f} clauses given to the assessor (NOT a recall@5)")
    print(f"  v2 precision {M.mean(p for p in v2p):.0%} (right clauses / clauses returned; low by design)")
    print("\nMisses at k=5 (v1):")
    for cid, w, g in rows:
        if not w <= set(g):
            print(f"  {cid}: wanted {sorted(w)} got {g}")


if __name__ == "__main__":
    main()
