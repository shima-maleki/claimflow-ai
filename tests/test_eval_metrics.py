"""Pure evaluation metrics, checked against hand-worked numbers. No API calls."""
import pytest

from eval import metrics as M


def test_ranking_metrics_on_a_worked_example():
    ranked, rel = ["a", "b", "c", "d", "e"], {"c", "z"}
    assert M.precision_at_k(ranked, rel, 1) == 0
    assert M.precision_at_k(ranked, rel, 3) == pytest.approx(1 / 3)
    assert M.precision_at_k(ranked, rel, 5) == pytest.approx(1 / 5)
    assert M.recall_at_k(ranked, rel, 3) == 0.5 and M.recall_at_k(ranked, rel, 5) == 0.5
    assert M.reciprocal_rank(ranked, rel) == pytest.approx(1 / 3)
    assert M.reciprocal_rank(["x"], rel) == 0.0
    assert M.recall_at_k(ranked, set(), 3) is None


def test_a_short_ranking_is_penalised_in_precision():
    assert M.precision_at_k(["a"], {"a"}, 5) == pytest.approx(1 / 5)


def test_mean_ignores_none():
    assert M.mean([1, None, 3]) == 2 and M.mean([None]) is None


def test_wilson_interval():
    lo, hi = M.wilson(39, 40)
    assert lo == pytest.approx(0.871, abs=0.002) and hi == pytest.approx(0.996, abs=0.002)
    assert M.wilson(0, 0) is None
    lo, hi = M.wilson(0, 10)
    assert lo == 0 and 0 < hi < 0.35


def row(exp, dec, **kw):
    return {"claim_id": kw.pop("cid", f"{exp}-{dec}"), "expected_decision": exp, "decision": dec, **kw}


def test_confusion_matrix_keeps_failures_out_of_the_decisions():
    rows = [row("covered", "covered"), row("covered", "ERROR"), row("needs_info", "covered"), row("needs_info", "needs_info")]
    cm = M.confusion_matrix(rows)
    assert cm["covered"] == {"covered": 1, "FAILED": 1}
    assert cm["needs_info"] == {"covered": 1, "needs_info": 1}


def test_unsafe_covered_counts_only_wrong_covered_answers():
    rows = [row("covered", "covered", cid="a"), row("not_covered", "covered", cid="b"),
            row("needs_info", "covered", cid="c"), row("partial", "ERROR", cid="d"), row("partial", "partial", cid="e")]
    u = M.unsafe_covered(rows)
    assert u["count"] == 2 and u["at_risk"] == 4 and u["rate"] == 0.5
    assert u["claim_ids"] == ["b", "c"] and u["by_expected"] == {"not_covered": 1, "needs_info": 1}
    assert M.unsafe_covered([row("covered", "covered")])["rate"] is None


def test_accuracy_counts_a_technical_failure_as_wrong():
    a = M.accuracy([row("covered", "covered"), row("covered", "FAILED")])
    assert a["correct"] == 1 and a["n"] == 2 and a["accuracy"] == 0.5 and a["ci95"] is not None


def test_reliability_separates_failures_from_sources():
    rows = [row("covered", "covered", assessment={"source": "llm"}),
            row("covered", "needs_info", assessment={"source": "fallback"}),
            row("not_covered", "not_covered", assessment={"source": "rules"}),
            row("covered", "ERROR", error="llm_timeout")]
    r = M.reliability(rows)
    assert r["technical_failures"] == 1 and r["failure_rate"] == 0.25 and r["failures_by_kind"] == {"llm_timeout": 1}
    assert r["answered_by"] == {"llm": 1, "fallback": 1, "rules": 1}
    assert r["fallback_rate"] == pytest.approx(1 / 3) and r["rules_rate"] == pytest.approx(1 / 3)


def test_cohen_kappa():
    assert M.cohen_kappa(["a", "b", "a", "b"], ["a", "b", "a", "b"]) == 1
    assert M.cohen_kappa(["a", "a", "b", "b"], ["a", "b", "a", "b"]) == 0
    assert M.cohen_kappa([], []) is None
    assert M.cohen_kappa(["a", "a"], ["a", "a"]) is None  # no variation: undefined, not "perfect"
