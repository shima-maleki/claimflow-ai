"""The tripwires in tests/conftest.py work, and nothing has tripped them so far in this run."""
import sys

import pytest

import tests.conftest as tw

orjson = pytest.importorskip("orjson")


def test_the_tripwire_records_an_orjson_call_and_reports_it():
    before = len(tw.ORJSON_CALLS)
    orjson.dumps({"a": 1})
    orjson.loads(b"[1]")
    assert [c[0] for c in tw.ORJSON_CALLS[before:]] == ["dumps", "loads"]
    assert any("orjson.dumps called from" in p for p in tw.unexpected_dependency_use())
    del tw.ORJSON_CALLS[before:]  # this test's own calls must not fail the run
    assert not any("orjson" in p for p in tw.unexpected_dependency_use())


def test_a_chroma_server_import_would_be_reported(monkeypatch):
    monkeypatch.setitem(sys.modules, "chromadb.server.fastapi", object())
    assert any("Chroma server module imported" in p for p in tw.unexpected_dependency_use())


def test_the_application_paths_use_neither_orjson_nor_the_chroma_server(tmp_path):
    """Real embedded Chroma retrieval, a workflow with checkpoints, and the API: none of it touches the advisory code."""
    import chromadb
    from fastapi.testclient import TestClient

    from app.main import create_app
    from app.rag.policy_index import build_index, retrieve
    from tests.test_graph import GOOD, make_graph

    col = build_index(chromadb.EphemeralClient())
    assert retrieve(col, "rear-ended at a junction", "A", 3)
    with TestClient(create_app(make_graph(GOOD, tmp_path))) as c:
        cid = c.post("/claims", json={"text": "x"}).json()["claim_id"]
        c.get("/claims"), c.get(f"/claims/{cid}")
        c.post(f"/claims/{cid}/decision", json={"action": "accept", "reviewer": "ann"})
    assert tw.unexpected_dependency_use() == []


def test_the_documented_assessment_is_still_true():
    text = open("docs/security-and-scalability.md").read()
    assert "orjson" in text and "tripwire" in text.lower()
