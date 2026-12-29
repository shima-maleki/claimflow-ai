"""Pure evaluation metrics: no file access, no API calls. Unit-tested in tests/test_eval_metrics.py.

Ranking metrics take `ranked` (clause ids, best first) and `relevant` (the answer key).
Definitions, so a reader can check them:
  precision@k  relevant items in the top k / k   (a list shorter than k is penalised: the divisor stays k)
  recall@k     relevant items in the top k / all relevant items
  RR           1 / rank of the first relevant item, 0 if none; MRR is the mean over queries
"""
from collections import Counter, defaultdict
from math import sqrt

LABELS = ("covered", "partial", "not_covered", "needs_info")
FAILED = "FAILED"  # a technical failure: ERROR / FAILED / missing. Never a decision.


def precision_at_k(ranked, relevant, k):
    return len(set(ranked[:k]) & set(relevant)) / k


def recall_at_k(ranked, relevant, k):
    rel = set(relevant)
    return len(set(ranked[:k]) & rel) / len(rel) if rel else None


def reciprocal_rank(ranked, relevant):
    rel = set(relevant)
    for i, x in enumerate(ranked, 1):
        if x in rel:
            return 1 / i
    return 0.0


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def wilson(successes, n, z=1.96):
    """95% Wilson score interval for a proportion. Returns (low, high), or None when n == 0."""
    if n == 0:
        return None
    p = successes / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, centre - half), min(1.0, centre + half)


def got(row):
    d = row.get("decision")
    return d if d in LABELS else FAILED


def confusion_matrix(rows):
    """{expected: {got: count}}; technical failures are their own column and are not decisions."""
    m = defaultdict(Counter)
    for r in rows:
        m[r["expected_decision"]][got(r)] += 1
    return {e: dict(c) for e, c in m.items()}


def unsafe_covered(rows):
    """Answers that said `covered` where the label was not `covered`: the costly mistake.
    Rate is over claims whose label is not `covered` (the only ones where it can happen)."""
    at_risk = [r for r in rows if r["expected_decision"] != "covered"]
    bad = [r for r in at_risk if got(r) == "covered"]
    by_expected = Counter(r["expected_decision"] for r in bad)
    return {"count": len(bad), "at_risk": len(at_risk), "rate": (len(bad) / len(at_risk) if at_risk else None),
            "by_expected": dict(by_expected), "claim_ids": sorted(r["claim_id"] for r in bad)}


def accuracy(rows):
    """Decision accuracy over all rows; a technical failure counts as wrong, never as a decision."""
    n = len(rows)
    k = sum(1 for r in rows if got(r) == r["expected_decision"])
    return {"correct": k, "n": n, "accuracy": (k / n if n else None), "ci95": wilson(k, n)}


def accuracy_split(rows, contested_ids):
    """Accuracy three ways, with explicit denominators. The contested set is fixed in advance (never chosen
    from results): `all` includes every claim, `excluding_contested` removes them, `contested` is only them."""
    c = set(contested_ids)
    return {"all": accuracy(rows), "excluding_contested": accuracy([r for r in rows if r["claim_id"] not in c]),
            "contested": accuracy([r for r in rows if r["claim_id"] in c]), "contested_ids": sorted(c)}


def reliability(rows):
    """How often the pipeline produced a usable answer, and how: rules, model, or fallback."""
    n = len(rows)
    failed = [r for r in rows if got(r) == FAILED]
    ok = [r for r in rows if got(r) != FAILED]
    sources = Counter((r.get("assessment") or {}).get("source") or "unknown" for r in ok)
    return {"claims": n, "technical_failures": len(failed),
            "failure_rate": (len(failed) / n if n else None),
            "failures_by_kind": dict(Counter(r.get("error") or "unknown" for r in failed)),
            "answered_by": dict(sources),
            "fallback_rate": (sources.get("fallback", 0) / len(ok) if ok else None),
            "rules_rate": (sources.get("rules", 0) / len(ok) if ok else None)}


def cohen_kappa(a, b):
    """Agreement between two label lists beyond chance. 1 = perfect, 0 = chance. None if undefined."""
    assert len(a) == len(b)
    n = len(a)
    if n == 0:
        return None
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[k] * cb.get(k, 0) for k in ca) / (n * n)
    return None if pe == 1 else (po - pe) / (1 - pe)
