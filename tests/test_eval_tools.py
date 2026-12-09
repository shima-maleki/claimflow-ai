"""Evaluation integrity: preserved results, labels, datasets and the offline tools. No API calls."""
import hashlib
import json
import re
from pathlib import Path

import pytest

from app.agents.validate import load_register
from app.rag.policy_index import clause_citations
from app.schemas.claim import LabelledClaim
from eval.adjusted_metrics import NoMeter, variants
from eval.citation_metrics import compute, load_gold
from eval.uncertainty_eval import load, summarise

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "eval" / "results"


# ---------------- provenance of the preserved results ----------------

def manifest_rows():
    rows = {}
    for line in (RESULTS / "MANIFEST.md").read_text().splitlines():
        m = re.match(r"\| `([^`]+)` \| `([0-9a-f]{16})` \| (.+) \| (.+) \| (.+) \| (.+) \| (.+) \|$", line)
        if m:
            rows[m[1]] = dict(sha=m[2], what=m[3], produced_by=m[4], config=m[5], when=m[6], caveats=m[7])
    return rows


def test_every_result_file_is_in_the_manifest_and_unmodified():
    files = {p.name for p in RESULTS.iterdir() if p.name != "MANIFEST.md"}
    rows = manifest_rows()
    assert files == set(rows), "every result file needs a provenance row, and every row needs its file"
    for name, row in rows.items():
        digest = hashlib.sha256((RESULTS / name).read_bytes()).hexdigest()
        assert digest.startswith(row["sha"]), f"{name} was modified after it was produced"


def test_every_row_names_the_implementation_and_configuration_that_produced_it():
    for name, row in manifest_rows().items():
        assert row["produced_by"].strip() and row["config"].strip() and row["when"].strip(), name
        assert any(k in row["produced_by"] for k in ("OLD", "EXPERIMENTAL")), name


def test_the_manifest_says_the_simplified_implementation_has_not_been_evaluated():
    text = (RESULTS / "MANIFEST.md").read_text()
    assert "has not been evaluated" in text
    assert "simplified" not in " ".join(r["produced_by"] for r in manifest_rows().values()).lower()


# ---------------- labels and datasets are preserved ----------------

@pytest.mark.parametrize("claim_id,label", [("claim_03", "covered"), ("claim_30", "not_covered"), ("claim_35", "not_covered")])
def test_the_three_reviewed_labels_are_unchanged(claim_id, label):
    assert json.loads((ROOT / "data" / "claims" / f"{claim_id}.json").read_text())["expected_decision"] == label


def test_the_disputed_label_keeps_its_original_value_and_the_correction_is_only_recorded():
    h11 = json.loads((ROOT / "data/eval/uncertainty_heldout/h11.json").read_text())
    assert h11["expected_decision"] == "covered" and h11["category"] == "control"
    corr = json.loads((ROOT / "data/eval/label_corrections.json").read_text())
    entry = corr["corrections"][0]
    assert entry["claim_id"] == "uncertainty_heldout_h11" and entry["status"].startswith("DISPUTED")
    assert entry["original"]["expected_decision"] == "covered" and entry["proposed"]["expected_decision"] == "needs_info"
    assert {d["claim_id"] for d in corr["known_data_defects_without_label_change"]} == {"uncertainty_dev_d06", "uncertainty_heldout_h04"}


def test_the_datasets_load_and_every_policy_number_is_in_the_register():
    register = load_register()
    assert len(load("dev")) == 13 and len(load("heldout")) == 16
    for p in list((ROOT / "data/eval").glob("*/*.json")) + list((ROOT / "data/claims").glob("claim_*.json")):
        c = LabelledClaim.model_validate_json(p.read_text())
        assert c.raw_text.strip()
        if c.expected.policy_number:
            assert c.expected.policy_number in register, c.claim_id


# ---------------- the original and post-hoc numbers can be recomputed from the saved files ----------------

def numbers(setname, label):
    claims = load(setname)
    results = json.loads((RESULTS / f"uncertainty_{setname}_{label}.json").read_text())["results"]
    out = {}
    for name, cs in variants(claims, json.loads((ROOT / "data/eval/label_corrections.json").read_text())).items():
        s = summarise(cs, {c.claim_id: results[c.claim_id] for c in cs}, NoMeter, 3)
        out[name] = round(s["decision_accuracy"], 4)
    return out


def test_the_original_and_post_hoc_heldout_numbers_are_reproducible():
    assert numbers("heldout", "v2") == {"original (as run)": 0.9375, "corrected (post-hoc)": 1.0, "excluded (post-hoc)": 1.0}
    assert numbers("heldout", "baseline") == {"original (as run)": 0.9167, "corrected (post-hoc)": 0.9792, "excluded (post-hoc)": 0.9778}


def test_summarising_saved_results_tolerates_a_missing_confidence():
    results = json.loads((RESULTS / "uncertainty_dev_v2.json").read_text())["results"]
    first = next(iter(results.values()))
    first[0] = {**first[0], "confidence": None}
    s = summarise(load("dev"), results, NoMeter, 3)
    assert s["decision_accuracy"] == 1.0 and s["mean_confidence_when_right"] is not None


# ---------------- the deterministic citation script ----------------

def test_citation_metrics_on_a_tiny_fixture():
    gold, register, corpus = load_gold(), load_register(), clause_citations()
    items = [("claim_01", "covered", ["A-1.1", "A-2.1"], False),      # right kind of clause, answer key is A-1.1 and A-2.1
             ("claim_01", "covered", ["A-2.1"], False),               # no cover clause: role problem, one key clause missing
             ("claim_01", "covered", ["B-1.1"], False),               # a clause from another policy: invalid
             ("claim_20", "not_covered", ["A-2.4"], True),            # rule-made: excluded from the role check
             ("claim_26", "needs_info", [], False)]                   # needs_info: presence does not apply
    s = compute(items, gold, register, corpus)
    assert s["assessments"] == 5
    assert s["presence"] == 1.0                                       # every definitive answer cites something
    assert s["validity"] == pytest.approx(3 / 4)                      # one clause belongs to another product
    assert s["roles"] == pytest.approx(2 / 3)                         # items 1 and 3 are role-correct; item 2 cites no cover clause
    assert s["recall"] == pytest.approx((1.0 + 0.5 + 0.0 + 1.0) / 4)


def test_rule_made_results_saved_before_source_existed_are_recognised_by_the_legacy_marker(tmp_path):
    from eval.citation_metrics import collect
    rows = [{"claim_id": "claim_20", "decision": "not_covered",
             "assessment": {"decision": "not_covered", "confidence": 1.0, "citations": [{"clause_id": "A-2.4", "text": "t"}]}},
            {"claim_id": "claim_11", "decision": "not_covered",
             "assessment": {"decision": "not_covered", "confidence": 0.8, "source": None, "citations": [{"clause_id": "C-4.1", "text": "t"}]}}]
    path = tmp_path / "saved.json"
    path.write_text(json.dumps(rows))
    got = list(collect([path]))
    assert [(c, rule) for c, _, _, rule in got] == [("claim_20", True), ("claim_11", False)]


# ---------------- the evaluation runner itself (normally exercised only against the live API) ----------------

def test_one_run_turns_a_structured_assessment_into_json_safe_results(monkeypatch):
    from types import SimpleNamespace
    import eval.uncertainty_eval as ue
    from app.schemas.claim import Assessment, ExtractedClaim, Fact, MissingInfo
    a = Assessment(decision="needs_info", reasoning="r", source="llm", confidence=None, basis="insufficient_information",
                   facts=[Fact(key="k", status="verified", holds=True, source="s", method="m")],
                   missing_information=[MissingInfo(question="Was it locked?", kind="exclusion", clause_id="A-3.6")],
                   suppressed_questions=[MissingInfo(question="Period?", kind="fact", fact_key="policy_in_force")])
    monkeypatch.setattr(ue, "run_pipeline", lambda *a_, **k: SimpleNamespace(assessment=a, extracted=ExtractedClaim()))
    claim = load("dev")[0]
    out = ue.one_run(claim, None, None, None)
    json.dumps(out)  # must be serialisable: this is what gets written to the results file
    assert out["missing_information"] == ["Was it locked?"] and out["source"] == "llm" and out["confidence"] is None
    assert out["assessment"]["suppressed_questions"][0]["question"] == "Period?"


def test_one_run_records_a_technical_failure_as_failed_never_as_a_decision(monkeypatch):
    import eval.uncertainty_eval as ue
    from app.core.errors import PipelineError
    def boom(*a, **k):
        raise PipelineError("llm_rate_limited", True)
    monkeypatch.setattr(ue, "run_pipeline", boom)
    out = ue.one_run(load("dev")[0], None, None, None)
    assert out == {"decision": "FAILED", "error": "llm_rate_limited"}
