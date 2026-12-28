"""The evaluation runner end to end, with a stubbed pipeline and a fake client: no API calls, nothing written to the repo."""
import json
from types import SimpleNamespace

import pytest

from app.pipeline import PipelineResult
from app.schemas.claim import Assessment, Citation, Decision, ExtractedClaim, RuleResult
from eval import dataset, run_all
from eval import runstore as R

KW = dict(model="m", max_tokens=2048, system="s", messages=[{"role": "user", "content": "hi"}])


@pytest.fixture
def env(monkeypatch, tmp_path):
    inner = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: SimpleNamespace(
        usage=SimpleNamespace(input_tokens=1000, output_tokens=500))))
    monkeypatch.setattr(run_all, "get_client", lambda: inner)
    monkeypatch.setattr(run_all, "create_run", lambda rid: R.create_run(rid, tmp_path))
    monkeypatch.setattr(run_all, "git_state", lambda: {"commit": "a" * 40, "branch": "test", "dirty": False})

    def pipeline(raw, col, register, client):
        client.messages.create(**KW)  # goes through the spending guard
        a = Assessment(decision=Decision.COVERED, reasoning="r", source="llm",
                       citations=[Citation(clause_id="A-1.1", text="t", section="What is covered")])
        return PipelineResult(extracted=ExtractedClaim(), rules=RuleResult(), clauses=[], assessment=a)
    monkeypatch.setattr(run_all, "run_pipeline", pipeline)
    return tmp_path


def test_a_run_writes_sealed_results_with_reproducibility_metadata(env):
    run_all.main("run-001", budget_usd=5.0, max_claims=3)
    d = env / "run-001"
    assert sorted(p.name for p in d.iterdir()) == ["CHECKSUMS.sha256", "metadata.json", "report.md", "results.json"]
    assert R.verify_run(d) == []
    meta = json.loads((d / "metadata.json").read_text())
    assert meta["git"]["commit"] == "a" * 40 and meta["budget_usd"] == 5.0 and meta["claims_run"] == 3
    assert meta["dataset"]["split"] == "claims" and len(meta["dataset"]["fingerprint_sha256"]) == 64
    assert meta["prices_usd_per_million"] == {"input": run_all.PRICE_IN, "output": run_all.PRICE_OUT}
    assert meta["aborted_by_guard"] is None and meta["spent_usd"] == pytest.approx(3 * 0.007)
    assert len(json.loads((d / "results.json").read_text())) == 3


def test_the_report_separates_citation_correctness_from_faithfulness(env):
    run_all.main("run-002", budget_usd=5.0, max_claims=3)
    text = (env / "run-002" / "report.md").read_text()
    for needle in ("Confusion matrix", "Unsafe `covered`", "Pipeline reliability", "Wilson",
                   "Citation correctness (deterministic) is NOT faithfulness", "**Not measured in this run.**"):
        assert needle in text, needle


def test_the_spending_guard_stops_the_run_and_says_so(env):
    run_all.main("run-003", budget_usd=0.03, max_claims=10)  # two calls fit, the third could exceed
    meta = json.loads((env / "run-003" / "metadata.json").read_text())
    assert meta["claims_run"] == 2 and meta["aborted_by_guard"] and meta["spent_usd"] <= 0.03
    assert "stopped by the spending guard" in (env / "run-003" / "report.md").read_text()
    assert R.verify_run(env / "run-003") == []


def test_a_budget_too_small_for_one_call_still_leaves_an_honest_record(env):
    run_all.main("run-004", budget_usd=0.001, max_claims=3)
    meta = json.loads((env / "run-004" / "metadata.json").read_text())
    assert meta["claims_run"] == 0 and meta["aborted_by_guard"]
    assert "No claims were evaluated" in (env / "run-004" / "report.md").read_text()


def test_a_run_id_cannot_be_reused(env):
    run_all.main("run-005", budget_usd=5.0, max_claims=1)
    before = (env / "run-005" / "results.json").read_bytes()
    with pytest.raises(FileExistsError):
        run_all.main("run-005", budget_usd=5.0, max_claims=1)
    assert (env / "run-005" / "results.json").read_bytes() == before


def test_the_held_out_split_needs_explicit_confirmation(env):
    with pytest.raises(SystemExit, match="confirm-heldout"):
        run_all.main("run-006", budget_usd=5.0, split="heldout")
    assert not (env / "run-006").exists()


def test_a_dirty_working_tree_is_refused_unless_allowed(env, monkeypatch):
    monkeypatch.setattr(run_all, "git_state", lambda: {"commit": "a" * 40, "branch": "t", "dirty": True})
    with pytest.raises(SystemExit, match="uncommitted"):
        run_all.main("run-007", budget_usd=5.0, max_claims=1)
    assert not (env / "run-007").exists()
    run_all.main("run-008", budget_usd=5.0, max_claims=1, allow_dirty=True)
    assert json.loads((env / "run-008" / "metadata.json").read_text())["git"]["dirty"] is True


def test_the_runner_cannot_overwrite_the_step_7_report():
    with pytest.raises(PermissionError):
        run_all.write_report([{}], run_all.Path("docs/eval-report.md"))


def test_a_budget_is_mandatory_on_the_command_line():
    import subprocess, sys
    r = subprocess.run([sys.executable, "-m", "eval.run_all", "--run-id", "x-run"], capture_output=True, text=True,
                       cwd=R.ROOT)
    assert r.returncode == 2 and "--budget-usd" in r.stderr


# ---------------- versioned dataset ----------------

def test_split_sizes_and_the_original_labels():
    assert [len(dataset.split_files(s)) for s in ("claims", "dev", "heldout")] == [40, 13, 16]
    claims, applied = dataset.load_claims("heldout", "v1")
    assert applied == [] and next(c for c in claims if c.claim_id.endswith("h11")).expected_decision.value == "covered"


def test_v2_applies_only_approved_overlay_entries_and_leaves_files_alone(tmp_path, monkeypatch):
    overlay = tmp_path / "label_overlay.json"
    overlay.write_text(json.dumps({"approved_corrections": [
        {"claim_id": "claim_03", "set": {"expected_decision": "needs_info"}, "reason": "test", "approved_by": "owner"}]}))
    monkeypatch.setattr(dataset, "OVERLAY", overlay)
    v1, _ = dataset.load_claims("claims", "v1")
    v2, applied = dataset.load_claims("claims", "v2")
    pick = lambda cs: next(c for c in cs if c.claim_id == "claim_03").expected_decision.value
    assert pick(v1) == "covered" and pick(v2) == "needs_info" and len(applied) == 1
    assert dataset.load_claims("claims", "v1")[0][2].expected_decision.value == v1[2].expected_decision.value


def test_the_committed_overlay_has_no_unapproved_corrections():
    assert dataset.load_overlay() == []


def test_an_invalid_overlay_value_is_rejected_not_silently_applied(tmp_path, monkeypatch):
    overlay = tmp_path / "o.json"
    overlay.write_text(json.dumps({"approved_corrections": [{"claim_id": "claim_03", "set": {"expected_decision": "maybe"}}]}))
    monkeypatch.setattr(dataset, "OVERLAY", overlay)
    with pytest.raises(Exception):
        dataset.load_claims("claims", "v2")
