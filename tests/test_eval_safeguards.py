"""Protection of historical results and the spending guard. No API calls: the client is a fake."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from eval import safeguards as S

ROOT = S.ROOT


def test_historical_files_are_exactly_as_recorded():
    assert S.verify_historical() == []


@pytest.mark.parametrize("path", ["eval/results/new.json", "eval/results/MANIFEST.md", "eval/results.json",
                                  "docs/eval-report.md", "data/claims/claim_01.json",
                                  "data/eval/uncertainty_heldout/h01.json", "data/policies/policy_a.md",
                                  "data/policy_register.json"])
def test_historical_paths_cannot_be_written(path):
    with pytest.raises(PermissionError):
        S.assert_writable(ROOT / path)


@pytest.mark.parametrize("path", ["eval/results_current/x/results.json", "data/eval_v2/label_overlay.json", "docs/verification.md"])
def test_new_result_paths_are_allowed(path):
    S.assert_writable(ROOT / path)


def test_a_changed_historical_file_would_be_detected(monkeypatch, tmp_path):
    rec = tmp_path / "rec.json"
    snap = S.snapshot()
    victim = next(iter(snap))
    snap[victim] = "0" * 64
    rec.write_text(json.dumps({"files": snap}))
    monkeypatch.setattr(S, "CHECKSUMS", rec)
    assert S.verify_historical() == [f"modified: {victim}"]


def fake_inner(tin=100, tout=50):
    calls = []
    def create(**kw):
        calls.append(kw)
        return SimpleNamespace(usage=SimpleNamespace(input_tokens=tin, output_tokens=tout))
    return SimpleNamespace(messages=SimpleNamespace(create=create)), calls


KW = dict(model="m", max_tokens=1000, system="s", messages=[{"role": "user", "content": "hi"}])


def test_a_budget_is_required():
    inner, _ = fake_inner()
    for bad in (None, 0, -1):
        with pytest.raises(ValueError):
            S.SpendGuard(inner, bad, 2, 10)


def test_the_guard_counts_tokens_and_cost():
    inner, calls = fake_inner(1_000_000, 100_000)
    g = S.SpendGuard(inner, 100.0, 2.0, 10.0)
    g.messages.create(**KW)
    assert (g.tin, g.tout, g.calls) == (1_000_000, 100_000, 1) and g.cost == pytest.approx(3.0)
    assert not g.tripped and len(calls) == 1


def test_a_call_that_could_exceed_the_budget_is_refused_before_it_is_made():
    inner, calls = fake_inner()
    g = S.SpendGuard(inner, 0.005, 2.0, 10.0)  # worst case of KW is 1000 tokens x $10/M = $0.01
    with pytest.raises(S.BudgetExceeded):
        g.messages.create(**KW)
    assert g.tripped and calls == []  # nothing was sent


def test_spending_stops_once_the_budget_is_nearly_used():
    inner, calls = fake_inner(tin=10_000, tout=1_000)  # $0.03 per call (output within max_tokens)
    g = S.SpendGuard(inner, 0.10, 2.0, 10.0)
    done = 0
    with pytest.raises(S.BudgetExceeded):
        for _ in range(10):
            g.messages.create(**KW)
            done += 1
    assert done == 3 and g.cost <= 0.10 and len(calls) == 3  # a 4th could reach $0.12


def test_the_call_limit():
    inner, _ = fake_inner()
    g = S.SpendGuard(inner, 100.0, 2.0, 10.0, max_calls=1)
    g.messages.create(**KW)
    with pytest.raises(S.BudgetExceeded):
        g.messages.create(**KW)
    assert g.tripped
