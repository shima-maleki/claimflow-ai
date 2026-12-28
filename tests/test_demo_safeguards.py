"""Public-demo safeguards: session isolation, input and count limits, the banner, and the container and compose settings.
Every safeguard is OFF by default, and the default behaviour is tested to be the original one. No API calls."""
import re
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from app.core.config import settings
from app.main import create_app
from tests.test_graph import GOOD, make_graph

ROOT = Path(__file__).resolve().parent.parent
A, B = "a" * 32, "b" * 32


def hdr(sid):
    return {"X-Session-Id": sid}


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(make_graph(GOOD, tmp_path))) as c:
        yield c


@pytest.fixture
def iso(client, monkeypatch):
    monkeypatch.setattr(settings, "session_isolation", True)
    return client


def submit(c, sid, text="x"):
    r = c.post("/claims", json={"text": text}, headers=hdr(sid))
    assert r.status_code == 200, r.text
    return r.json()["claim_id"]


# ---------------- cross-session isolation ----------------

def test_a_session_sees_only_its_own_claims(iso):
    a1, a2, b1 = submit(iso, A), submit(iso, A), submit(iso, B)
    assert {c["claim_id"] for c in iso.get("/claims", headers=hdr(A)).json()} == {a1, a2}
    assert {c["claim_id"] for c in iso.get("/claims", headers=hdr(B)).json()} == {b1}
    assert iso.get("/claims", headers=hdr("c" * 32)).json() == []


def test_another_session_cannot_read_decide_or_retry_a_claim(iso):
    cid = submit(iso, A)
    missing = iso.get(f"/claims/{uuid.uuid4()}", headers=hdr(B))
    for r in (iso.get(f"/claims/{cid}", headers=hdr(B)),
              iso.post(f"/claims/{cid}/decision", json={"action": "accept", "reviewer": "mallory"}, headers=hdr(B)),
              iso.post(f"/claims/{cid}/retry", headers=hdr(B))):
        assert r.status_code == 404 and r.json() == missing.json()  # indistinguishable from a claim that does not exist
    assert iso.get(f"/claims/{cid}", headers=hdr(A)).json()["status"] == "awaiting_review"  # untouched by the attempts
    assert iso.get(f"/claims/{cid}", headers=hdr(A)).json().get("final") is None


def test_the_owner_can_still_review_and_close_its_claim(iso):
    cid = submit(iso, A)
    d = iso.post(f"/claims/{cid}/decision", json={"action": "accept", "reviewer": "ann"}, headers=hdr(A))
    assert d.status_code == 200 and d.json()["outcome"] == "covered"
    assert iso.post(f"/claims/{cid}/decision", json={"action": "accept", "reviewer": "ann"}, headers=hdr(A)).status_code == 409


def test_a_session_id_that_is_a_prefix_of_another_does_not_leak(iso):
    short, long_ = "d" * 16, "d" * 24
    c_long = submit(iso, long_)
    assert iso.get("/claims", headers=hdr(short)).json() == []
    assert iso.get(f"/claims/{c_long}", headers=hdr(short)).status_code == 404


@pytest.mark.parametrize("bad", [None, "", "short", "G" * 32, "a" * 100, "../" + "a" * 20, "a" * 16 + "."])
def test_a_missing_or_malformed_session_id_is_refused(iso, bad):
    h = {} if bad is None else hdr(bad)
    assert iso.post("/claims", json={"text": "x"}, headers=h).status_code == 400
    assert iso.get("/claims", headers=h).status_code == 400
    assert iso.get(f"/claims/{A}.{uuid.uuid4()}", headers=h).status_code == 400


def test_the_session_id_cannot_be_forged_through_the_claim_id(iso):
    cid = submit(iso, A)
    assert iso.get(f"/claims/{cid}", headers=hdr(B)).status_code == 404
    assert iso.get(f"/claims/{A}.{uuid.uuid4()}", headers=hdr(B)).status_code == 404


def test_default_behaviour_is_unchanged_without_isolation(client):
    cid = client.post("/claims", json={"text": "x"}).json()["claim_id"]  # no header needed
    assert "." not in cid and uuid.UUID(cid)  # a plain uuid, as before
    assert client.post("/claims", json={"text": "x"}, headers=hdr(A)).status_code == 200  # a header is simply ignored
    assert len(client.get("/claims", headers=hdr(B)).json()) == 2  # nothing is hidden
    assert client.get(f"/claims/{cid}", headers=hdr(B)).status_code == 200


# ---------------- limits ----------------

def test_limits_are_off_by_default():
    assert (settings.session_isolation, settings.max_claim_chars, settings.max_request_bytes,
            settings.max_claims_per_session, settings.max_total_claims) == (False, 0, 0, 0, 0)


def test_an_unlimited_claim_text_is_still_accepted_by_default(client):
    assert client.post("/claims", json={"text": "x" * 200_000}).status_code == 200


def test_a_too_long_claim_text_is_refused_and_not_stored(iso, monkeypatch):
    monkeypatch.setattr(settings, "max_claim_chars", 100)
    assert iso.post("/claims", json={"text": "x" * 101}, headers=hdr(A)).status_code == 413
    assert iso.get("/claims", headers=hdr(A)).json() == []
    assert iso.post("/claims", json={"text": "x" * 100}, headers=hdr(A)).status_code == 200


def test_a_large_request_body_is_refused(client, monkeypatch):
    monkeypatch.setattr(settings, "max_request_bytes", 1000)
    r = client.post("/claims", json={"text": "x" * 5000})
    assert r.status_code == 413 and "limited" in r.json()["detail"]
    assert client.get("/claims").json() == []
    assert client.post("/claims", json={"text": "short"}).status_code == 200
    big = client.post("/claims/x/decision", json={"action": "refer", "reviewer": "r", "justification": "y" * 5000})
    assert big.status_code == 413  # the limit covers every endpoint


def test_a_session_cannot_exceed_its_claim_allowance(iso, monkeypatch):
    monkeypatch.setattr(settings, "max_claims_per_session", 2)
    submit(iso, A), submit(iso, A)
    assert iso.post("/claims", json={"text": "x"}, headers=hdr(A)).status_code == 429
    assert iso.post("/claims", json={"text": "x"}, headers=hdr(B)).status_code == 200  # others are not affected


def test_the_demo_stops_accepting_claims_when_full(iso, monkeypatch):
    monkeypatch.setattr(settings, "max_total_claims", 2)
    submit(iso, A), submit(iso, B)
    r = iso.post("/claims", json={"text": "x"}, headers=hdr("c" * 32))
    assert r.status_code == 503 and r.headers["retry-after"]


# ---------------- UI: banner, session id, limit ----------------

UI = str(ROOT / "ui" / "review.py")


def run_ui(monkeypatch, env=None):
    seen = []

    def fake_request(method, url, **kw):
        seen.append(kw.get("headers", {}))
        return SimpleNamespace(status_code=200, json=lambda: [], raise_for_status=lambda: None)

    monkeypatch.setattr("httpx.request", fake_request)
    for k, v in (env or {}).items():
        monkeypatch.setenv(k, v)
    return AppTest.from_file(UI, default_timeout=30).run(), seen


def test_no_banner_and_the_sample_picker_by_default(monkeypatch):
    monkeypatch.delenv("DEMO_BANNER", raising=False)
    at, _ = run_ui(monkeypatch)
    assert not at.exception and not [w for w in at.warning if "SCRIPTED" in w.value]
    assert any(s.key == "sample" for s in at.selectbox)


def test_the_scripted_model_banner_is_shown_at_the_top_when_enabled(monkeypatch):
    at, _ = run_ui(monkeypatch, {"DEMO_BANNER": "SCRIPTED-MODEL DEMO: canned answers. Synthetic data only."})
    assert not at.exception
    assert at.warning[0].value.startswith("SCRIPTED-MODEL DEMO") and "Synthetic data only" in at.warning[0].value
    assert not any(s.key == "sample" for s in at.selectbox)  # the real-model samples are replaced by the keyword hint
    assert any("Use synthetic text only" in c.value for c in at.sidebar.caption)


def test_the_ui_sends_one_session_id_per_browser_session(monkeypatch):
    at, seen = run_ui(monkeypatch)
    ids = {h["X-Session-Id"] for h in seen}
    assert len(ids) == 1 and re.fullmatch(r"[0-9a-f]{32}", ids.pop())
    at.run()  # a rerun keeps the same id
    assert len({h["X-Session-Id"] for h in seen}) == 1
    _, seen2 = run_ui(monkeypatch)  # another browser session gets another id
    assert {h["X-Session-Id"] for h in seen2} != {h["X-Session-Id"] for h in seen}


def test_the_claim_text_box_has_the_configured_limit(monkeypatch):
    at, _ = run_ui(monkeypatch, {"MAX_CLAIM_CHARS": "2000"})
    assert at.text_area(key="claim_text").max_chars == 2000
    monkeypatch.delenv("MAX_CLAIM_CHARS")
    at, _ = run_ui(monkeypatch)
    assert not at.text_area(key="claim_text").max_chars  # no limit (0 / None)


# ---------------- container and compose settings (static) ----------------

def dockerfile_lines():
    return [l.strip() for l in (ROOT / "Dockerfile").read_text().splitlines() if l.strip() and not l.strip().startswith("#")]


def test_the_image_runs_as_a_non_root_user_with_the_model_baked_in():
    lines = dockerfile_lines()
    assert any(l.startswith("USER ") and l != "USER root" for l in lines)
    user_at = next(i for i, l in enumerate(lines) if l.startswith("USER "))
    assert lines.index(next(l for l in lines if l.startswith("CMD"))) > user_at
    assert any("useradd" in l and "10001" in l for l in lines)
    warm = next(i for i, l in enumerate(lines) if "DefaultEmbeddingFunction" in l)
    copy_code = next(i for i, l in enumerate(lines) if l.startswith("COPY") and "requirements" not in l)
    assert user_at < warm < copy_code  # downloaded as the app user, before the code is copied
    assert any("/state" in l and "chown" in l for l in lines)  # a volume mounted there is writable


def test_requirements_exclude_the_tokenizers_release_that_breaks_the_embedding():
    assert re.search(r"^tokenizers<1\s*$", (ROOT / "requirements.txt").read_text(), re.M)


@pytest.fixture(scope="module")
def demo():
    return yaml.safe_load((ROOT / "docker-compose.demo.yml").read_text())


def test_the_demo_has_no_api_key_and_no_paid_model_access(demo):
    text = (ROOT / "docker-compose.demo.yml").read_text()
    code = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
    assert "env_file" not in code and "ANTHROPIC" not in code.upper()
    for name, svc in demo["services"].items():
        assert not any(k.upper().startswith("ANTHROPIC") for k in (svc.get("environment") or {})), name
    assert "smoke_server.py" in demo["services"]["api"]["command"]  # the scripted model, not the real one
    src = (ROOT / "tests" / "smoke" / "smoke_server.py").read_text()
    assert "get_client" not in src and "anthropic_api_key" not in src.lower()  # it never builds a real client


def test_the_demo_enables_every_safeguard(demo):
    api, ui = demo["services"]["api"], demo["services"]["ui"]
    env = api["environment"]
    assert env["SESSION_ISOLATION"] == "1" and int(env["MAX_CLAIM_CHARS"]) > 0 and int(env["MAX_REQUEST_BYTES"]) > 0
    assert int(env["MAX_CLAIMS_PER_SESSION"]) > 0 and int(env["MAX_TOTAL_CLAIMS"]) > 0
    banner = ui["environment"]["DEMO_BANNER"]
    assert "SCRIPTED" in banner and "Synthetic data only" in banner and "canned" in banner
    assert int(ui["environment"]["MAX_CLAIM_CHARS"]) == int(env["MAX_CLAIM_CHARS"])


def test_the_demo_containers_are_resource_limited_and_unprivileged(demo):
    for name, svc in demo["services"].items():
        assert svc["mem_limit"] and float(svc["cpus"]) <= 1 and svc["pids_limit"], name
        assert svc["cap_drop"] == ["ALL"] and "no-new-privileges:true" in svc["security_opt"], name
        assert svc["restart"] == "unless-stopped", name
        assert "privileged" not in svc and "user" not in svc or svc["user"] != "root", name


def test_secrets_and_state_stay_out_of_the_image():
    ignore = (ROOT / ".dockerignore").read_text().split()
    assert ".env" in ignore and ".venv" in ignore and any(p.startswith("*.db") for p in ignore)
