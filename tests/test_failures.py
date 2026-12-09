"""Error handling: every technical failure ends as an explicit failed claim, never a decision.
All Claude/Chroma/DB failures are simulated, so these tests are free and deterministic."""
import json
import logging
import sqlite3
from types import SimpleNamespace

import anthropic
import httpx
import pytest
from chromadb.errors import ChromaError
from fastapi.testclient import TestClient
from langgraph.checkpoint.sqlite import SqliteSaver

from app.agents.extract import extract_claim
from app.agents.graph import Deps, build_graph
from app.agents.validate import load_register
from app.core.config import settings
from app.core.errors import PipelineError, StepFailure, translate
from app.core.llm import call_tool, get_client
from app.core.retry import retry_call
from app.main import create_app
from app.schemas.claim import Assessment, Citation, Decision
from tests.test_graph import GOOD

REQ = httpx.Request("POST", "https://api.test")
REG = load_register()
CLAUSE = Citation(clause_id="A-1.1", text="collision")
COVERED = Assessment(decision=Decision.COVERED, reasoning="ok", confidence=0.9, citations=[CLAUSE])


def status_err(cls, code):
    return cls("x", response=httpx.Response(code, request=REQ), body=None)


# (factory, expected kind, retryable)
SDK_ERRORS = [
    (lambda: anthropic.APITimeoutError(request=REQ), "llm_timeout", True),
    (lambda: anthropic.APIConnectionError(message="down", request=REQ), "llm_network", True),
    (lambda: status_err(anthropic.RateLimitError, 429), "llm_rate_limited", True),
    (lambda: status_err(anthropic.InternalServerError, 500), "llm_unavailable", True),
    (lambda: status_err(anthropic.InternalServerError, 529), "llm_unavailable", True),
    (lambda: status_err(anthropic.AuthenticationError, 401), "llm_auth", False),
    (lambda: status_err(anthropic.PermissionDeniedError, 403), "llm_auth", False),
    (lambda: status_err(anthropic.BadRequestError, 400), "llm_request_rejected", False),
]


class Script:
    """A fake dependency: each call takes the next step (raise it if it is an exception)."""

    def __init__(self, *steps, default=None):
        self.steps, self.default, self.calls = list(steps), default, 0

    def __call__(self, *a):
        self.calls += 1
        step = self.steps.pop(0) if self.steps else self.default
        if isinstance(step, BaseException):
            raise step
        return step


def build(tmp_path, extract=None, retrieve=None, assess=None, sleeps=None):
    deps = Deps(register=REG, extract=extract or Script(default=GOOD),
                retrieve=retrieve or Script(default=[CLAUSE]), assess=assess or Script(default=COVERED),
                sleep=(sleeps.append if sleeps is not None else (lambda d: None)))
    db = sqlite3.connect(tmp_path / "cp.db", check_same_thread=False)
    return build_graph(deps, SqliteSaver(db)), deps


def client_for(tmp_path, **kw):
    graph, deps = build(tmp_path, **kw)
    return TestClient(create_app(graph)), deps


# ---------- 1. classification and the LLM layer ----------

@pytest.mark.parametrize("factory,kind,retryable", SDK_ERRORS)
def test_sdk_errors_are_classified_and_not_retried_a_second_time(factory, kind, retryable):
    class Boom:
        calls = 0
        def __init__(self): self.messages = self
        def create(self, **kw):
            Boom.calls += 1
            raise factory()
    with pytest.raises(PipelineError) as e:
        call_tool(Boom(), "s", "u", {"name": "t"}, lambda x: x)
    assert (e.value.kind, e.value.retryable) == (kind, retryable)
    assert Boom.calls == 1  # the SDK already retried; we must not multiply the attempts


def test_unknown_exceptions_are_internal_errors():
    assert translate(sqlite3.OperationalError("locked")).kind == "storage_error"
    assert translate(ChromaError()).kind == "retrieval_failed"
    e = translate(ZeroDivisionError())
    assert (e.kind, e.retryable) == ("internal_error", False)


def test_client_uses_explicit_timeout_and_sdk_retries():
    c = get_client()
    assert c.max_retries == settings.llm_max_retries
    assert getattr(c.timeout, "read", c.timeout) == settings.llm_timeout_s != 600


def fake_claude(*payloads):  # dict -> tool call, None -> prose answer
    it, st = iter(payloads), {"calls": 0}
    def create(**kw):
        st["calls"] += 1
        p = next(it)
        return SimpleNamespace(content=[SimpleNamespace(type="tool_use", id="t", input=p) if p is not None
                                        else SimpleNamespace(type="text", text="I refuse")])
    return SimpleNamespace(messages=SimpleNamespace(create=create)), st


@pytest.mark.parametrize("payloads,reason", [
    ([{"incident_date": "SECRET-NOT-A-DATE"}] * 2, "incident_date"),
    ([None, None], "no_tool_call"),
])
def test_invalid_output_is_bounded_and_never_logs_claim_values(caplog, payloads, reason):
    caplog.set_level(logging.INFO, logger="claimflow")
    client, st = fake_claude(*payloads)
    with pytest.raises(PipelineError) as e:
        extract_claim("text", client)
    assert e.value.kind == "invalid_output" and st["calls"] == 2  # exactly max_attempts
    logged = [str(r.fields) for r in caplog.records if r.getMessage() == "llm_output_rejected"]
    assert len(logged) == 2 and all(reason in x for x in logged)
    assert not any("SECRET" in x for x in logged)


# ---------- 2. retry helper ----------

def test_backoff_doubles_is_capped_and_bounded():
    sleeps, calls = [], []
    def fail():
        calls.append(1)
        raise OSError("x")
    with pytest.raises(OSError):
        retry_call(fail, attempts=5, base=1.0, cap=2.0, retry_on=(OSError,), sleep=sleeps.append, rng=lambda: 1.0)
    assert len(calls) == 5 and sleeps == [1.0, 2.0, 2.0, 2.0]  # doubles, then capped


def test_full_jitter_scales_the_delay():
    sleeps = []
    out = iter([OSError(), OSError(), "ok"])
    def fn():
        v = next(out)
        if isinstance(v, Exception):
            raise v
        return v
    assert retry_call(fn, attempts=3, base=0.2, retry_on=(OSError,), sleep=sleeps.append, rng=lambda: 0.5) == "ok"
    assert sleeps == [pytest.approx(0.1), pytest.approx(0.2)]


def test_non_retryable_errors_are_raised_immediately():
    calls = []
    def fn():
        calls.append(1)
        raise KeyError("bug")
    with pytest.raises(KeyError):
        retry_call(fn, attempts=3, retry_on=(OSError,), sleep=lambda d: None)
    assert len(calls) == 1


# ---------- 3. a technical failure is never a coverage decision ----------

def test_outage_marks_the_claim_failed_with_no_decision_anywhere(tmp_path):
    client, deps = client_for(tmp_path, extract=Script(status_err(anthropic.RateLimitError, 429)))
    with client as c:
        r = c.post("/claims", json={"text": "x"})
        body = r.json()
        assert r.status_code == 503 and r.headers["retry-after"] and body["status"] == "failed"
        assert body["failure"]["kind"] == "llm_rate_limited" and body["failure"]["retryable"] is True
        assert "assessment" not in body and '"decision"' not in json.dumps(body)
        cid = body["claim_id"]
        state = c.get(f"/claims/{cid}").json()  # a first-step failure must still be readable (not 404)
        assert state["status"] == "failed" and "assessment" not in state and "final" not in state
        assert c.post(f"/claims/{cid}/decision", json={"action": "accept", "reviewer": "a"}).status_code == 409
        listed = c.get("/claims", params={"status": "failed"}).json()
        assert [x["claim_id"] for x in listed] == [cid] and listed[0]["ai_decision"] is None
        assert c.get("/claims", params={"status": "awaiting_review"}).json() == []


@pytest.mark.parametrize("factory,kind,retryable", SDK_ERRORS)
def test_every_llm_failure_class_surfaces_as_failed_with_the_right_status_code(tmp_path, factory, kind, retryable):
    client, _ = client_for(tmp_path, assess=Script(factory()))
    with client as c:
        r = c.post("/claims", json={"text": "x"})
        assert r.json()["failure"]["kind"] == kind and r.json()["failure"]["step"] == "assess"
        assert r.status_code == (503 if retryable else 500)
        assert ("retry-after" in r.headers) is retryable
        assert "decision" not in r.json().get("failure", {})


def test_invalid_llm_output_is_a_failure_not_a_needs_info_decision(tmp_path):
    claude, _ = fake_claude({"claimed_amount": -1}, {"claimed_amount": -1})
    client, _ = client_for(tmp_path, extract=lambda t: extract_claim(t, claude))
    with client as c:
        r = c.post("/claims", json={"text": "x"})
        assert r.json()["failure"]["kind"] == "invalid_output"
        state = c.get(f"/claims/{r.json()['claim_id']}").json()
        assert state["status"] == "failed" and "assessment" not in state


def test_unexpected_bug_is_a_non_retryable_internal_error(tmp_path):
    client, _ = client_for(tmp_path, assess=Script(ZeroDivisionError()))
    with client as c:
        r = c.post("/claims", json={"text": "x"})
        assert r.status_code == 500 and r.json()["failure"]["kind"] == "internal_error"
        assert "ZeroDivision" not in json.dumps(r.json())  # raw exception text is not exposed


# ---------- 4. retrieval failures ----------

def test_transient_retrieval_errors_are_retried_with_backoff(tmp_path):
    sleeps = []
    client, deps = client_for(tmp_path, retrieve=Script(OSError("x"), ChromaError(), default=[CLAUSE]), sleeps=sleeps)
    with client as c:
        assert c.post("/claims", json={"text": "x"}).json()["status"] == "awaiting_review"
    assert deps.retrieve.calls == 3 and len(sleeps) == 2 and all(0 <= d <= 2 for d in sleeps)


def test_persistent_retrieval_failure_is_bounded_and_blocks_assessment(tmp_path):
    sleeps = []
    client, deps = client_for(tmp_path, retrieve=Script(*[OSError("x")] * 9), sleeps=sleeps)
    with client as c:
        r = c.post("/claims", json={"text": "x"})
    assert r.json()["failure"]["kind"] == "retrieval_failed" and deps.retrieve.calls == 3
    assert deps.assess.calls == 0  # never assess without policy evidence


def test_retrieval_code_bug_is_not_retried(tmp_path):
    client, deps = client_for(tmp_path, retrieve=Script(KeyError("bug")))
    with client as c:
        assert c.post("/claims", json={"text": "x"}).json()["failure"]["kind"] == "internal_error"
    assert deps.retrieve.calls == 1


# ---------- 5. recovery ----------

def test_retry_resumes_at_the_failed_step_without_rerunning_earlier_steps(tmp_path):
    client, deps = client_for(tmp_path, assess=Script(status_err(anthropic.RateLimitError, 429), default=COVERED))
    with client as c:
        cid = c.post("/claims", json={"text": "x"}).json()["claim_id"]
        failed = c.get(f"/claims/{cid}").json()
        assert failed["extracted"] and failed["rules"] and "assessment" not in failed  # progress kept
        r = c.post(f"/claims/{cid}/retry")
        assert r.status_code == 200 and r.json()["status"] == "awaiting_review"
        state = c.get(f"/claims/{cid}").json()
        assert state["failure"] is None and state["retries"] == 1
        assert [e["summary"].startswith("FAILED") for e in state["audit"]] == [False, False, False, True, False]
        assert (deps.extract.calls, deps.assess.calls) == (1, 2)  # extraction was not paid for twice
        assert c.post(f"/claims/{cid}/decision", json={"action": "accept", "reviewer": "a"}).status_code == 200


def test_a_failure_in_the_very_first_step_can_be_retried(tmp_path):
    client, deps = client_for(tmp_path, extract=Script(anthropic.APITimeoutError(request=REQ), default=GOOD))
    with client as c:
        cid = c.post("/claims", json={"text": "x"}).json()["claim_id"]
        assert c.get(f"/claims/{cid}").json()["failure"]["step"] == "extract"
        assert c.post(f"/claims/{cid}/retry").json()["status"] == "awaiting_review"
    assert deps.extract.calls == 2


def test_manual_retries_are_bounded(tmp_path):
    client, deps = client_for(tmp_path, assess=Script(*[status_err(anthropic.RateLimitError, 429)] * 20))
    with client as c:
        cid = c.post("/claims", json={"text": "x"}).json()["claim_id"]
        for _ in range(settings.max_claim_retries):
            assert c.post(f"/claims/{cid}/retry").status_code == 503
        r = c.post(f"/claims/{cid}/retry")
        assert r.status_code == 409 and "limit" in r.json()["detail"]
    assert deps.assess.calls == 1 + settings.max_claim_retries


def test_only_failed_claims_can_be_retried(tmp_path):
    client, _ = client_for(tmp_path)
    with client as c:
        cid = c.post("/claims", json={"text": "x"}).json()["claim_id"]  # awaiting_review
        assert c.post(f"/claims/{cid}/retry").status_code == 409
        assert c.post("/claims/nope/retry").status_code == 404


def test_failed_claim_survives_a_restart_and_can_be_recovered(tmp_path):
    client, _ = client_for(tmp_path, assess=Script(status_err(anthropic.InternalServerError, 500)))
    with client as c:
        cid = c.post("/claims", json={"text": "x"}).json()["claim_id"]
    client2, _ = client_for(tmp_path)  # "restart": new graph, new app, same database, healthy dependencies
    with client2 as c:
        assert c.get(f"/claims/{cid}").json()["status"] == "failed"
        assert c.post(f"/claims/{cid}/retry").json()["status"] == "awaiting_review"


def test_claim_left_midway_by_a_crash_is_reported_interrupted_and_resumable(tmp_path):
    graph, _ = build(tmp_path, assess=Script(status_err(anthropic.RateLimitError, 429), default=COVERED))
    cfg = {"configurable": {"thread_id": "t1"}}
    with pytest.raises(StepFailure):  # the process "dies" before the API can record the failure
        graph.invoke({"claim_id": "t1", "raw_text": "x"}, cfg)
    with TestClient(create_app(graph)) as c:  # a fresh server process: nothing is running t1
        assert c.get("/claims/t1").json()["status"] == "interrupted"
        assert c.post("/claims/t1/retry").json()["status"] == "awaiting_review"


# ---------- 6. storage failures ----------

class BrokenGraph:
    checkpointer = SimpleNamespace(list=lambda cfg: [])
    def get_state(self, cfg): raise sqlite3.OperationalError("database is locked")
    def invoke(self, *a, **kw): raise sqlite3.OperationalError("database is locked")


def test_database_errors_become_503_not_500_or_a_decision():
    with TestClient(create_app(BrokenGraph())) as c:
        for r in (c.get("/claims/x"), c.post("/claims", json={"text": "x"})):
            assert r.status_code == 503 and r.json()["error"] == "storage_error" and r.headers["retry-after"]
            assert "locked" not in r.text  # internals are not leaked


# ---------- 7. structured logging ----------

def test_failures_are_logged_with_claim_id_and_without_claim_content(tmp_path, caplog):
    caplog.set_level(logging.INFO, logger="claimflow")
    client, _ = client_for(tmp_path, assess=Script(status_err(anthropic.RateLimitError, 429), default=COVERED))
    with client as c:
        cid = c.post("/claims", json={"text": "claimant SECRET-NAME-XYZ rear-ended"}).json()["claim_id"]
        c.post(f"/claims/{cid}/retry")
    events = {r.getMessage(): r.fields for r in caplog.records if hasattr(r, "fields")}
    assert events["step_failed"]["claim_id"] == cid and events["step_failed"]["step"] == "assess"
    assert events["step_failed"]["kind"] == "llm_rate_limited" and events["claim_retry"]["retry"] == 1
    assert not any("SECRET" in str(r.fields) or "SECRET" in r.getMessage() for r in caplog.records if hasattr(r, "fields"))
