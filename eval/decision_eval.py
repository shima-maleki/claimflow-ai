"""End-to-end evaluation: raw text -> decision. Run: python -m eval.decision_eval"""
import time
from collections import Counter, defaultdict
from pathlib import Path

import chromadb

from app.agents.validate import load_register
from app.core.llm import get_client
from app.pipeline import run_pipeline
from app.rag.policy_index import build_index
from app.schemas.claim import LabelledClaim


def main():
    col, register, client = build_index(chromadb.EphemeralClient()), load_register(), get_client()
    claims = [LabelledClaim.model_validate_json(p.read_text())
              for p in sorted(Path("data/claims").glob("claim_*.json"))]
    ok, by_cat, wrong, times = 0, defaultdict(lambda: [0, 0]), [], []
    cite_any, cite_n, flag_ok = 0, 0, 0
    for c in claims:
        t = time.time()
        r = run_pipeline(c.raw_text, col, register, client)
        times.append(time.time() - t)
        a = r.assessment
        hit = a.decision == c.expected_decision
        ok += hit
        by_cat[c.category][0] += hit
        by_cat[c.category][1] += 1
        if not hit:
            wrong.append((c.claim_id, c.expected_decision.value, a.decision.value, a.reasoning[:110]))
        if c.expected_clauses:
            cite_n += 1
            cite_any += bool(set(c.expected_clauses) & {x.clause_id for x in a.citations})
        flag_ok += set(a.risk_flags) == set(c.expected_flags)
    n = len(claims)
    print(f"\nDecision accuracy: {ok}/{n} = {ok / n:.0%}")
    for cat, (h, t) in by_cat.items():
        print(f"  {cat:12} {h}/{t}")
    print(f"Expected clause cited (any): {cite_any}/{cite_n}")
    print(f"Risk flags exactly right:    {flag_ok}/{n}")
    print(f"Latency per claim: avg {sum(times) / n:.1f}s, max {max(times):.1f}s")
    print("\nWrong decisions:")
    for w in wrong:
        print("  ", w)


if __name__ == "__main__":
    main()
