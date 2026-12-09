"""Guarantees of the error-handling design, each proven by a test:
  A. no retry loop ever exceeds its configured limit (including the REAL SDK against a local stub)
  B. a technical failure is never converted into an insurance decision
  C. audit history survives failures, retries, restarts and the final decision
  D. secrets and claim text never reach logs or error responses
  E. concurrent retries cannot trigger duplicate workflow executions (single process)
No test here calls the real Anthropic API."""
import contextlib
import http.server
import json
import logging
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import anthropic
import pytest
from fastapi.testclient import TestClient

from app.agents.assess import assess_claim
from app.agents.extract import extract_claim
from app.core.config import settings
from app.core.errors import PipelineError
from app.core.llm import call_tool, get_client
from app.main import create_app
from app.schemas.claim import Decision
from tests.test_failures import (COVERED, REQ, SDK_ERRORS, Script, build, client_for, fake_claude,
                                 status_err)

WHY = "Photos show the damage is pre-existing, so we override the recommendation."
DECISION_WORDS = {d.value for d in Decision} | {"referred"}
SECRET_KEY, SECRET_TEXT = "sk-ant-api03-SUPERSECRETKEY", "SECRET-CLAIMANT-ZED"


class Slow(Script):
    """Script with latency, to widen race windows in concurrency tests."""

    def __init__(self, *steps, delay=0.15, **kw):
        super().__init__(*steps, **kw)
        self.delay = delay

    def __call__(self, *a):
        time.sleep(self.delay)
        return super().__call__(*a)


def rate_limits(n):
    return [status_err(anthropic.RateLimitError, 429) for _ in range(n)]


def strings(o):
    if isinstance(o, str):
        yield o
    elif isinstance(o, dict):
        for v in o.values():
            yield from strings(v)
    elif isinstance(o, list):
        for v in o:
            yield from strings(v)


# ================= A. limits are never exceeded =================

class _Stub(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        self.server.hits += 1
        self.rfile.read(int(self.headers.get("content-length", 0)))
        body = b'{"type":"error","error":{"type":"api_error","message":"stub"}}'
        self.send_response(self.server.status)
        for k, v in {"content-type": "application/json", "retry-after-ms": "10",
                     "content-length": str(len(body))}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@contextlib.contextmanager
def stub_server(status):
    srv = http.server.HTTPServer(("127.0.0.1", 0), _Stub)
    srv.status, srv.hits = status, 0
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield srv
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.mark.parametrize("status,kind,retried", [
    (500, "llm_unavailable", True), (529, "llm_unavailable", True), (429, "llm_rate_limited", True),
    (401, "llm_auth", False), (400, "llm_request_rejected", False)])
def test_real_sdk_makes_exactly_the_configured_number_of_http_attempts(status, kind, retried, monkeypatch):
    """The REAL Anthropic SDK client talking to a local stub (not the real API)."""
    monkeypatch.setattr(settings, "anthropic_api_key", "test-key-not-real")  # the SDK refuses to send without a key
    with stub_server(status) as srv:
        client = get_client().with_options(base_url=f"http://127.0.0.1:{srv.server_address[1]}")
        assert client.base_url.host == "127.0.0.1"  # can never reach the real API
        with pytest.raises(PipelineError) as e:
            call_tool(client, "s", "u", {"name": "t", "input_schema": {"type": "object"}}, lambda x: x)
    assert e.value.kind == kind
    assert srv.hits == (1 + settings.llm_max_retries if retried else 1)


def test_manual_retries_cap_total_llm_calls_for_a_claim(tmp_path):
    claude, st = fake_claude(*[{"claimed_amount": -1}] * 60)  # always invalid
    client, _ = client_for(tmp_path, extract=lambda t: extract_claim(t, claude))
    with client as c:
        cid = c.post("/claims", json={"text": "x"}).json()["claim_id"]
        codes = [c.post(f"/claims/{cid}/retry").status_code for _ in range(settings.max_claim_retries + 3)]
    assert codes == [503] * settings.max_claim_retries + [409] * 3
    assert st["calls"] == 2 * (1 + settings.max_claim_retries)  # 2 content attempts x (1 run + N retries)


# ================= B. failures are never decisions =================

def assert_failed_without_any_decision(c, r):
    body = r.json()
    assert r.status_code in (500, 503) and body["status"] == "failed"
    assert not set(strings(body)) & DECISION_WORDS, "a decision word appeared in a failure response"
    cid = body["claim_id"]
    state = c.get(f"/claims/{cid}").json()
    assert state["status"] == "failed" and not {"assessment", "final", "human"} & set(state)
    row = next(x for x in c.get("/claims").json() if x["claim_id"] == cid)
    assert row["ai_decision"] is None and row["final"] is None and row["status"] == "failed"
    for d in ({"action": "accept", "reviewer": "a"}, {"action": "refer", "reviewer": "a", "justification": WHY},
              {"action": "override", "reviewer": "a", "outcome": "covered", "justification": WHY}):
        assert c.post(f"/claims/{cid}/decision", json=d).status_code == 409  # nobody can finalise it


@pytest.mark.parametrize("point", ["extract", "assess"])
@pytest.mark.parametrize("factory,kind,retryable", SDK_ERRORS)
def test_llm_failures_never_produce_a_decision(tmp_path, point, factory, kind, retryable):
    client, _ = client_for(tmp_path, **{point: Script(factory())})
    with client as c:
        assert_failed_without_any_decision(c, c.post("/claims", json={"text": "x"}))


def test_persistent_retrieval_failure_never_produces_a_decision(tmp_path):
    client, _ = client_for(tmp_path, retrieve=Script(*[OSError("x")] * 9))
    with client as c:
        assert_failed_without_any_decision(c, c.post("/claims", json={"text": "x"}))


@pytest.mark.parametrize("point", ["extract", "assess"])
def test_invalid_output_never_becomes_a_decision_or_needs_info(tmp_path, point):
    if point == "extract":
        claude, _ = fake_claude({"claimed_amount": -1}, {"claimed_amount": -1})
        kw = {"extract": lambda t: extract_claim(t, claude)}
    else:  # the model cites a clause it was never given, twice
        bad = {"decision": "needs_info", "reasoning": "x", "cited_clause_ids": ["Z-9.9"], "confidence": 0.1}
        claude, _ = fake_claude(bad, bad)
        kw = {"assess": lambda c_, r_, cl_: assess_claim(c_, r_, cl_, claude)}
    client, _ = client_for(tmp_path, **kw)
    with client as c:
        r = c.post("/claims", json={"text": "x"})
        assert r.json()["failure"]["kind"] == "invalid_output"
        assert_failed_without_any_decision(c, r)


# ================= C. audit history is preserved =================

def test_audit_history_survives_failures_retries_restart_and_the_decision(tmp_path):
    client, deps = client_for(tmp_path, assess=Script(*rate_limits(2), default=COVERED))
    with client as c:
        cid = c.post("/claims", json={"text": "x"}).json()["claim_id"]
        a0 = c.get(f"/claims/{cid}").json()["audit"]
        assert c.post(f"/claims/{cid}/retry").status_code == 503  # fails again
        a1 = c.get(f"/claims/{cid}").json()["audit"]
        assert c.post(f"/claims/{cid}/retry").status_code == 200  # recovers
        a2 = c.get(f"/claims/{cid}").json()["audit"]
    client2, _ = client_for(tmp_path)  # restart: new graph and app on the same database
    with client2 as c:
        a3 = c.get(f"/claims/{cid}").json()["audit"]
        assert c.post(f"/claims/{cid}/decision", json={"action": "accept", "reviewer": "a"}).status_code == 200
        a4 = c.get(f"/claims/{cid}").json()["audit"]
    assert a1[:len(a0)] == a0 and a2[:len(a1)] == a1 and a3 == a2 and a4[:len(a3)] == a3  # append-only
    assert [e["step"] for e in a4] == ["extract", "validate", "retrieve", "assess", "assess", "assess", "human_review"]
    assert [e["summary"].startswith("FAILED") for e in a4] == [False, False, False, True, True, False, False]
    stamps = [e["at"] for e in a4]
    assert stamps == sorted(stamps)  # chronological


# ================= D. no secrets or claim text in logs / error responses =================

def log_blob(caplog):
    fmt = logging.Formatter()
    return "\n".join(r.getMessage() + str(getattr(r, "fields", "")) + (fmt.formatException(r.exc_info) if r.exc_info else "")
                     + (r.exc_text or "") for r in caplog.records)


class LeakyBrokenGraph:
    """A graph whose storage errors carry secrets in their message (worst case)."""
    checkpointer = None
    def get_state(self, cfg): raise sqlite3.OperationalError(f"locked {SECRET_KEY} {SECRET_TEXT}")
    def invoke(self, *a, **kw): raise sqlite3.OperationalError(f"locked {SECRET_KEY} {SECRET_TEXT}")


@pytest.mark.parametrize("point", ["extract", "retrieve", "assess", "invalid_output", "invalid_citation", "storage"])
def test_secrets_and_claim_text_never_reach_logs_or_error_responses(tmp_path, caplog, monkeypatch, point):
    monkeypatch.setattr(settings, "anthropic_api_key", SECRET_KEY)
    caplog.set_level(logging.DEBUG)  # everything, including third-party libraries
    msg = f"upstream said {SECRET_KEY} about {SECRET_TEXT}"
    if point == "storage":
        graph_app = create_app(LeakyBrokenGraph())
    elif point == "invalid_output":
        claude, _ = fake_claude({"incident_date": SECRET_TEXT}, {"incident_date": SECRET_TEXT})
        graph_app = None
        kw = {"extract": lambda t: extract_claim(t, claude)}
    elif point == "invalid_citation":  # the model echoes claim text as a clause id
        bad = {"decision": "covered", "reasoning": "x", "cited_clause_ids": [SECRET_TEXT], "confidence": 0.5}
        claude, _ = fake_claude(bad, bad)
        graph_app = None
        kw = {"assess": lambda c_, r_, cl_: assess_claim(c_, r_, cl_, claude)}
    else:
        kw = {point: Script(*[(OSError(msg) if point == "retrieve" else RuntimeError(msg))] * 9)}
    client = TestClient(graph_app) if point == "storage" else client_for(tmp_path, **kw)[0]
    seen = []
    with client as c:
        r = c.post("/claims", json={"text": f"claimant {SECRET_TEXT} was rear-ended"})
        seen += [r.text, str(r.headers)]
        if point != "storage":
            cid = r.json()["claim_id"]
            r2 = c.post(f"/claims/{cid}/retry")
            state = c.get(f"/claims/{cid}").json()
            seen += [r2.text, str(r2.headers), json.dumps(state["failure"]), json.dumps(state["audit"]),
                     c.post(f"/claims/{cid}/decision", json={"action": "accept", "reviewer": "a"}).text]
        else:
            seen.append(c.get("/claims/x").text)
    blob = "\n".join(seen) + log_blob(caplog)
    assert SECRET_KEY not in blob and SECRET_TEXT not in blob
    # the failure WAS logged (so the blob is not trivially empty), just without the secrets
    assert any(r.getMessage() in ("step_failed", "storage_error") for r in caplog.records)


# ================= E. concurrent retries =================

def test_concurrent_retries_run_the_workflow_exactly_once(tmp_path):
    client, deps = client_for(tmp_path, assess=Slow(*rate_limits(1), default=COVERED))
    with client as c:
        cid = c.post("/claims", json={"text": "x"}).json()["claim_id"]  # fails once
        with ThreadPoolExecutor(10) as pool:
            codes = list(pool.map(lambda _: c.post(f"/claims/{cid}/retry").status_code, range(10)))
        state = c.get(f"/claims/{cid}").json()
    assert sorted(codes) == [200] + [409] * 9
    assert (deps.extract.calls, deps.assess.calls) == (1, 2)  # one original run + ONE retry, not ten
    assert state["retries"] == 1 and state["failure"] is None
    assert [e["step"] for e in state["audit"]].count("assess") == 2  # the failed attempt + the success


def test_concurrent_retries_cannot_exceed_the_retry_limit(tmp_path):
    client, deps = client_for(tmp_path, assess=Slow(*rate_limits(50)))
    with client as c:
        cid = c.post("/claims", json={"text": "x"}).json()["claim_id"]
        with ThreadPoolExecutor(12) as pool:
            codes = list(pool.map(lambda _: c.post(f"/claims/{cid}/retry").status_code, range(12)))
        state = c.get(f"/claims/{cid}").json()
    assert sorted(codes) == [409] * (12 - settings.max_claim_retries) + [503] * settings.max_claim_retries
    assert deps.assess.calls == 1 + settings.max_claim_retries and state["retries"] == settings.max_claim_retries


def test_a_claim_being_processed_is_not_reported_as_interrupted_and_cannot_be_retried(tmp_path):
    client, deps = client_for(tmp_path, assess=Slow(default=COVERED, delay=0.6))
    with client as c, ThreadPoolExecutor(1) as pool:
        fut = pool.submit(lambda: c.post("/claims", json={"text": "x"}))
        time.sleep(0.3)  # assess is still running
        listed = c.get("/claims").json()
        assert listed and listed[0]["status"] == "processing"  # not "interrupted"
        assert c.post(f"/claims/{listed[0]['claim_id']}/retry").status_code == 409  # no second execution
        assert fut.result().json()["status"] == "awaiting_review"
    assert (deps.extract.calls, deps.assess.calls) == (1, 1)
