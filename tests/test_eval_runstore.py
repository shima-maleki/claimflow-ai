"""One immutable directory per run, with checksums. Uses a temporary folder: nothing is written to the repo."""
import os
import stat

import pytest

from eval import runstore as R


def test_a_run_id_can_be_used_once(tmp_path):
    R.create_run("run-001", tmp_path)
    with pytest.raises(FileExistsError):
        R.create_run("run-001", tmp_path)


@pytest.mark.parametrize("bad", ["", "ab", "../x", "Run 1", "a/b", ".hidden"])
def test_bad_run_ids_are_refused(bad, tmp_path):
    with pytest.raises(ValueError):
        R.create_run(bad, tmp_path)


def test_a_run_cannot_be_created_inside_the_historical_results():
    with pytest.raises(PermissionError):
        R.create_run("run-001", R.ROOT / "eval" / "results")
    assert not (R.ROOT / "eval" / "results" / "run-001").exists()


def sealed(tmp_path):
    d = R.create_run("run-002", tmp_path)
    R.write_json(d / "results.json", [{"a": 1}])
    (d / "report.md").write_text("report")
    R.seal(d)
    return d


def test_a_sealed_run_verifies_and_is_read_only(tmp_path):
    d = sealed(tmp_path)
    assert R.verify_run(d) == [] and R.verify_all(tmp_path) == []
    assert not os.stat(d / "results.json").st_mode & stat.S_IWUSR


def test_tampering_after_sealing_is_detected(tmp_path):
    d = sealed(tmp_path)
    (d / "results.json").chmod(0o644)
    (d / "results.json").write_text("[]")
    assert R.verify_run(d) == ["run-002/results.json: modified after it was sealed"]


def test_an_added_or_removed_file_is_detected(tmp_path):
    d = sealed(tmp_path)
    (d / "extra.txt").write_text("x")
    (d / "report.md").chmod(0o644)
    (d / "report.md").unlink()
    assert set(R.verify_run(d)) == {"run-002/report.md: missing", "run-002/extra.txt: not in the checksums"}


def test_an_unsealed_run_is_reported(tmp_path):
    d = R.create_run("run-003", tmp_path)
    assert "not sealed" in R.verify_run(d)[0]


def test_the_repository_has_no_tampered_runs():
    assert R.verify_all() == []


def test_dataset_fingerprint_changes_with_content(tmp_path):
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_text("1"), b.write_text("2")
    f1 = R.dataset_fingerprint([a, b])
    assert f1 == R.dataset_fingerprint([b, a])  # order does not matter
    b.write_text("3")
    assert R.dataset_fingerprint([a, b]) != f1
