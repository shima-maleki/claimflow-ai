"""The runtime guard against the orjson advisories: it blocks orjson, the application still works under it, and it can be switched off."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

orjson = pytest.importorskip("orjson")
ROOT = Path(__file__).resolve().parent.parent
GUARD = str(ROOT / "deploy" / "guard")


def run(code, guard=True, **env):
    e = {**os.environ, "PYTHONPATH": os.pathsep.join(([GUARD] if guard else []) + [str(ROOT)])}
    e.pop("ALLOW_ORJSON", None)
    e.update(env)
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT, env=e, timeout=180)


def test_without_the_guard_orjson_works():
    r = run("import orjson;print(orjson.dumps({'a':1}))", guard=False)
    assert r.returncode == 0 and "a" in r.stdout


@pytest.mark.parametrize("call", ["orjson.dumps({'a': 1})", "orjson.loads(b'[1]')", "orjson.dumps([[[1]]])"])
def test_with_the_guard_every_orjson_call_fails_closed(call):
    r = run(f"import orjson\n{call}")
    assert r.returncode != 0 and "BLOCKED: orjson." in r.stderr and "RuntimeError" in r.stderr


def test_the_guard_message_never_contains_the_data():
    r = run("import os, orjson\norjson.dumps({'secret': os.environ['CLAIM_TEXT']})", CLAIM_TEXT="claim-text-123")  # the value is only in the environment
    assert r.returncode != 0 and "BLOCKED" in r.stderr
    assert "claim-text-123" not in r.stderr and "claim-text-123" not in r.stdout


def test_it_covers_how_the_dependencies_call_orjson():
    """chromadb does `import orjson` / `import orjson as json`; calls look up the attribute at call time, so the guard catches them."""
    r = run("import chromadb.api.base_http_client as b\nb.json.dumps({'a': 1})")
    assert r.returncode != 0 and "BLOCKED" in r.stderr


def test_the_kill_switch_turns_the_guard_off():
    r = run("import orjson;print(orjson.dumps([1]))", ALLOW_ORJSON="1")
    assert r.returncode == 0 and "[1]" in r.stdout


def test_the_application_works_under_the_guard(tmp_path):
    """Real embedded Chroma retrieval, the workflow with checkpoints, and the API: none of it reaches orjson."""
    code = f'''
import chromadb
from fastapi.testclient import TestClient
from app.main import create_app
from app.rag.policy_index import build_index, retrieve
from tests.test_graph import GOOD, make_graph
from pathlib import Path
import orjson
assert orjson.dumps.__name__ == "dumps" and orjson.dumps.__module__ != "orjson", "the guard is not active"
col = build_index(chromadb.EphemeralClient())
assert retrieve(col, "rear-ended at a junction", "A", 3)
with TestClient(create_app(make_graph(GOOD, Path({str(tmp_path)!r})))) as c:
    cid = c.post("/claims", json={{"text": "x"}}).json()["claim_id"]
    assert c.get("/claims").status_code == 200 and c.get("/claims/" + cid).status_code == 200
    assert c.post("/claims/" + cid + "/decision", json={{"action": "accept", "reviewer": "ann"}}).status_code == 200
print("ok under guard")
'''
    r = run(code)
    assert r.returncode == 0 and "ok under guard" in r.stdout and "BLOCKED" not in r.stderr, r.stderr[-600:]


def test_the_image_installs_the_guard_before_the_code_runs():
    lines = [l.strip() for l in (ROOT / "Dockerfile").read_text().splitlines() if l.strip() and not l.strip().startswith("#")]
    assert "ENV PYTHONPATH=/opt/guard" in lines
    assert any("deploy/guard/sitecustomize.py" in l and l.startswith("COPY") for l in lines)
    assert not any(l.startswith("ENV") and "ALLOW_ORJSON" in l for l in lines)
