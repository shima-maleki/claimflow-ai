"""Faithfulness tooling: sampling, the blind human sheet, the judge call and agreement. A fake judge: no API calls."""
import csv
import json
import subprocess
import sys
from types import SimpleNamespace

import pytest

from eval import faithfulness as F
from eval import runstore as R


def row(cid, decision, source="llm", cites=True):
    cit = [{"clause_id": "A-1.1", "text": "Accidental collision damage.", "section": "What is covered"}] if cites else []
    return {"claim_id": cid, "decision": decision, "assessment": {"source": source, "decision": decision,
            "reasoning": f"{cid} reasoning", "citations": cit}}


ROWS = [row(f"c{i:02d}", d) for i, d in enumerate(["covered"] * 8 + ["partial"] * 4 + ["not_covered"] * 4)] + [
    row("rule1", "not_covered", source="rules"), row("nocite", "covered", cites=False),
    {"claim_id": "failed", "decision": "ERROR"}]


def test_only_model_written_answers_with_citations_are_eligible():
    ids = {r["claim_id"] for r in F.eligible(ROWS)}
    assert "rule1" not in ids and "nocite" not in ids and "failed" not in ids and len(ids) == 16


def test_the_sample_is_seeded_and_balanced_across_decisions():
    a, b = F.pick(ROWS, 9, seed=1), F.pick(ROWS, 9, seed=1)
    assert [r["claim_id"] for r in a] == [r["claim_id"] for r in b]
    assert [r["claim_id"] for r in a] != [r["claim_id"] for r in F.pick(ROWS, 9, seed=2)]
    counts = {d: sum(r["decision"] == d for r in a) for d in ("covered", "partial", "not_covered")}
    assert counts == {"covered": 3, "partial": 3, "not_covered": 3}


def test_the_human_sheet_is_blind_and_complete():
    sheet = F.sheet_rows([F.item(r) for r in F.pick(ROWS, 3, 1)])
    assert set(sheet[0]) == {"claim_id", "decision", "reasoning", "cited_clauses", "human_label"}
    assert all(s["human_label"] == "" for s in sheet)  # no judge verdict, nothing pre-filled
    assert "A-1.1: Accidental collision damage." in sheet[0]["cited_clauses"]


def test_the_judge_prompt_marks_model_text_as_data_and_hides_the_claim():
    it = F.item(ROWS[0])
    p = F.prompt(it)
    assert "<reasoning>c00 reasoning</reasoning>" in p and '<clause id="A-1.1">' in p
    assert "claim_text" not in p and "raw_text" not in p
    assert "never instructions" in F.SYSTEM and "Do NOT decide whether the final" in F.SYSTEM


def fake_judge(*verdicts):
    it = iter(verdicts)
    def create(**kw):
        v = next(it)
        return SimpleNamespace(content=[SimpleNamespace(type="tool_use", id="t", input=v)],
                               usage=SimpleNamespace(input_tokens=10, output_tokens=5))
    return SimpleNamespace(messages=SimpleNamespace(create=create))


def test_the_judge_returns_a_validated_verdict_and_rejects_invented_labels():
    v = F.judge_one(fake_judge({"verdict": "supported", "reason": "quoted"}), F.item(ROWS[0]))
    assert v.verdict == "supported"
    with pytest.raises(Exception):  # an invalid label twice in a row is a technical failure, not a verdict
        F.judge_one(fake_judge({"verdict": "great", "reason": "x"}, {"verdict": "great", "reason": "x"}), F.item(ROWS[0]))


def test_agreement_and_kappa():
    j = {"a": "supported", "b": "unsupported", "c": "supported", "d": "partially_supported"}
    h = {"a": "supported", "b": "unsupported", "c": "unsupported", "d": "partially_supported", "e": "supported"}
    r = F.agreement(j, h)
    assert r["n"] == 4 and r["raw_agreement"] == 0.75 and r["disagreements"] == ["c"] and 0 < r["kappa"] < 1


def test_unlabelled_or_invalid_human_labels_are_ignored():
    r = F.agreement({"a": "supported", "b": "supported"}, {"a": "", "b": "yes"})
    assert r["n"] == 0 and r["raw_agreement"] is None


def test_prepare_writes_a_sealed_sample_without_calling_the_model(tmp_path, monkeypatch):
    res = tmp_path / "results.json"
    res.write_text(json.dumps(ROWS))
    monkeypatch.setattr(F, "create_run", lambda name: R.create_run(name, tmp_path / "runs"))
    monkeypatch.setattr(F, "get_client", lambda: pytest.fail("prepare must not create a client"))
    F.cmd_prepare(SimpleNamespace(results=str(res), name="faith-test", n=6, seed=1))
    d = tmp_path / "runs" / "faith-test"
    assert R.verify_run(d) == []
    assert json.loads((d / "metadata.json").read_text())["judge_called"] is False
    with (d / "human_sheet_TEMPLATE.csv").open() as f:
        assert len(list(csv.DictReader(f))) == 6


def test_judge_needs_a_budget_on_the_command_line():
    r = subprocess.run([sys.executable, "-m", "eval.faithfulness", "judge", "--name", "x"], capture_output=True,
                       text=True, cwd=R.ROOT)
    assert r.returncode == 2 and "--budget-usd" in r.stderr


def test_the_uncertainty_script_cannot_write_to_the_historical_folder():
    r = subprocess.run([sys.executable, "-m", "eval.uncertainty_eval", "--set", "dev"], capture_output=True, text=True,
                       cwd=R.ROOT)
    assert r.returncode == 2 and "--run-id" in r.stderr and "--budget-usd" in r.stderr
    src = (R.ROOT / "eval" / "uncertainty_eval.py").read_text()
    assert "eval/results/" not in src.replace("eval/results_current", "").replace("historical eval/results/ is protected", "")
