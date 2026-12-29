"""Pre-deployment hardening: claim limits under concurrency, rate limiting, scheduled cleanup, and no session ids in logs.
No API calls."""
import json
import logging
import sys
import threading
import time
import uuid
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from app.core import demo_cleanup
from app.core.config import settings
from app.core.ratelimit import SlidingWindow
from app.main import create_app, session_key
from tests.test_graph import GOOD, make_graph

A, B, C = "a" * 32, "b" * 32, "c" * 32
hdr = lambda sid, ip=None: {"X-Session-Id": sid, **({"X-Client-IP": ip} if ip else {})}


class SlowGraph:
    """Delays each workflow run, so concurrent submissions overlap the way real model calls do."""

    def __init__(self, g, delay=0.05):
        self._g, self._delay = g, delay

    def invoke(self, *a, **k):
        time.sleep(self._delay)
        return self._g.invoke(*a, **k)

    @property
    def checkpointer(self):
        return SlowSaver(self._g.checkpointer)  # listing claims takes a moment, which widens any check-then-act race

    def __getattr__(self, name):
        return getattr(self._g, name)


class SlowSaver:
    def __init__(self, saver):
        self._s = saver

    def list(self, *a, **k):
        items = list(self._s.list(*a, **k))
        time.sleep(0.02)
        return iter(items)

    def __getattr__(self, name):
        return getattr(self._s, name)


@pytest.fixture
def slow(tmp_path, monkeypatch):
    old_interval = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)  # switch threads far more often, so a missing lock shows up as a real race
    monkeypatch.setattr(settings, "session_isolation", True)
    try:
        with TestClient(create_app(SlowGraph(make_graph(GOOD, tmp_path)))) as c:
            yield c
    finally:
        sys.setswitchinterval(old_interval)


def burst(client, n, sid, ip=None):
    def one(_):
        return client.post("/claims", json={"text": "x"}, headers=hdr(sid, ip)).status_code
    with ThreadPoolExecutor(max_workers=n) as ex:
        return list(ex.map(one, range(n)))


# ---------------- claim limits cannot be bypassed by concurrent requests ----------------

def test_a_session_cannot_exceed_its_allowance_with_concurrent_requests(slow, monkeypatch):
    monkeypatch.setattr(settings, "max_claims_per_session", 5)
    codes = burst(slow, 40, A)
    assert codes.count(200) == 5 and codes.count(429) == 35
    assert len(slow.get("/claims", headers=hdr(A)).json()) == 5  # and only 5 are stored


def test_the_total_cap_holds_under_concurrency_across_sessions(slow, monkeypatch):
    monkeypatch.setattr(settings, "max_total_claims", 8)
    monkeypatch.setattr(settings, "max_claims_per_session", 20)
    with ThreadPoolExecutor(max_workers=3) as ex:
        results = list(ex.map(lambda s: burst(slow, 15, s), [A, B, C]))
    ok = sum(r.count(200) for r in results)
    assert ok == 8 and sum(r.count(503) for r in results) == 45 - 8
    stored = sum(len(slow.get("/claims", headers=hdr(s)).json()) for s in (A, B, C))
    assert stored == 8


def test_limits_are_released_if_a_claim_fails_to_start(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "session_isolation", True)
    monkeypatch.setattr(settings, "max_claims_per_session", 2)
    g = make_graph(GOOD, tmp_path)
    boom = {"n": 0}
    real = g.invoke

    def flaky(*a, **k):
        boom["n"] += 1
        if boom["n"] == 1:
            raise RuntimeError("storage down")
        return real(*a, **k)
    wrapped = type("G", (), {"invoke": staticmethod(flaky), "__getattr__": lambda self, n: getattr(g, n)})()
    with TestClient(create_app(wrapped), raise_server_exceptions=False) as c:
        assert c.post("/claims", json={"text": "x"}, headers=hdr(A)).status_code == 500
        assert c.post("/claims", json={"text": "x"}, headers=hdr(A)).status_code == 200
        assert c.post("/claims", json={"text": "x"}, headers=hdr(A)).status_code == 200  # the failed attempt did not keep a place


# ---------------- rate limiting ----------------

def test_the_sliding_window_counts_per_key_and_expires():
    now = [0.0]
    w = SlidingWindow(2, window_s=60, clock=lambda: now[0])
    assert w.allow("a")[0] and w.allow("a")[0]
    ok, retry = w.allow("a")
    assert not ok and 1 <= retry <= 61
    assert w.allow("b")[0]  # another key is independent
    now[0] = 61.0
    assert w.allow("a")[0]  # the window moved on


def test_rate_limits_are_off_by_default():
    assert (settings.rate_limit_requests_per_minute, settings.rate_limit_writes_per_minute,
            settings.rate_limit_global_writes_per_minute, settings.demo_ttl_minutes) == (0, 0, 0, 0)


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(make_graph(GOOD, tmp_path))) as c:
        yield c


def test_no_limit_without_configuration(client):
    assert all(client.post("/claims", json={"text": "x"}).status_code == 200 for _ in range(15))


def test_writes_are_limited_per_client_and_others_are_unaffected(client, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_writes_per_minute", 3)
    post = lambda ip: client.post("/claims", json={"text": "x"}, headers={"X-Client-IP": ip})
    assert [post("203.0.113.5").status_code for _ in range(3)] == [200, 200, 200]
    r = post("203.0.113.5")
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
    assert post("203.0.113.6").status_code == 200  # a different visitor is not affected


def test_reads_have_their_own_limit_and_health_is_exempt(client, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_requests_per_minute", 4)
    h = {"X-Client-IP": "203.0.113.7"}
    assert [client.get("/claims", headers=h).status_code for _ in range(4)] == [200] * 4
    assert client.get("/claims", headers=h).status_code == 429
    assert all(client.get("/health", headers=h).status_code == 200 for _ in range(10))  # health checks must not be limited


def test_a_global_limit_stops_a_visitor_who_rotates_addresses(client, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_global_writes_per_minute", 5)
    codes = [client.post("/claims", json={"text": "x"}, headers={"X-Client-IP": f"198.51.100.{i}"}).status_code
             for i in range(1, 9)]
    assert codes == [200] * 5 + [429] * 3


def test_a_malformed_client_address_cannot_be_used_to_get_a_fresh_allowance(client, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_writes_per_minute", 2)
    codes = [client.post("/claims", json={"text": "x"}, headers={"X-Client-IP": f"not-an-ip-{i}"}).status_code
             for i in range(5)]
    assert codes == [200, 200, 429, 429, 429]  # garbage falls back to the direct peer, one shared key


def test_rate_limit_applies_under_concurrency(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_writes_per_minute", 6)
    with TestClient(create_app(SlowGraph(make_graph(GOOD, tmp_path)))) as c:
        def one(_):
            return c.post("/claims", json={"text": "x"}, headers={"X-Client-IP": "203.0.113.9"}).status_code
        with ThreadPoolExecutor(max_workers=30) as ex:
            codes = list(ex.map(one, range(30)))
    assert codes.count(200) == 6 and codes.count(429) == 24


# ---------------- scheduled cleanup ----------------

def stored(c):
    return {t.config["configurable"]["thread_id"] for t in c.app.state.graph.checkpointer.list(None)}


def test_old_claims_are_deleted_and_fresh_ones_are_kept(client):
    ids = [client.post("/claims", json={"text": "x"}).json()["claim_id"] for _ in range(3)]
    locks = defaultdict(threading.Lock)
    g = client.app.state.graph
    ttl = timedelta(minutes=60)
    assert demo_cleanup.purge_expired(g, ttl, set(), lambda t: locks[t]) == []  # nothing is old yet
    later = datetime.now(timezone.utc) + timedelta(minutes=61)
    assert sorted(demo_cleanup.purge_expired(g, ttl, {ids[0]}, lambda t: locks[t], now=later)) == sorted(ids[1:])  # one is being processed
    assert stored(client) == {ids[0]}
    assert client.get(f"/claims/{ids[1]}").status_code == 404
    assert sorted(demo_cleanup.purge_expired(g, ttl, set(), lambda t: locks[t], now=later)) == [ids[0]]
    assert stored(client) == set() and client.get("/claims").json() == []


def test_the_cleanup_thread_runs_on_a_schedule_and_stops_at_shutdown(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "demo_ttl_minutes", 1)
    monkeypatch.setattr(settings, "demo_cleanup_interval_s", 0.05)
    calls = []
    monkeypatch.setattr(demo_cleanup, "purge_expired", lambda *a, **k: calls.append(1) or [])
    with TestClient(create_app(make_graph(GOOD, tmp_path))):
        deadline = time.time() + 3
        while len(calls) < 2 and time.time() < deadline:
            time.sleep(0.02)
        assert len(calls) >= 2
    time.sleep(0.2)
    n = len(calls)
    time.sleep(0.3)
    assert len(calls) == n  # stopped
    assert not any(t.name == "demo-cleanup" and t.is_alive() for t in threading.enumerate())


def test_no_cleanup_thread_without_a_ttl(client):
    assert not any(t.name == "demo-cleanup" for t in threading.enumerate())


# ---------------- session identifiers stay out of logs, responses and claim ids ----------------

def test_the_session_id_never_appears_in_logs_responses_or_claim_ids(tmp_path, monkeypatch, caplog, capfd):
    monkeypatch.setattr(settings, "session_isolation", True)
    sid = uuid.uuid4().hex
    caplog.set_level(logging.DEBUG)
    seen = []
    with TestClient(create_app(make_graph(GOOD, tmp_path))) as c:
        r = c.post("/claims", json={"text": "x"}, headers=hdr(sid)); seen.append(r)
        cid = r.json()["claim_id"]
        seen += [c.get("/claims", headers=hdr(sid)), c.get(f"/claims/{cid}", headers=hdr(sid)),
                 c.post(f"/claims/{cid}/decision", json={"action": "accept", "reviewer": "ann"}, headers=hdr(sid)),
                 c.get(f"/claims/{cid}", headers=hdr(uuid.uuid4().hex)),  # a 404 for another session
                 c.get("/claims", headers={"X-Session-Id": "bad id"})]  # a 400
    assert cid.startswith(session_key(sid) + ".") and sid not in cid and len(session_key(sid)) == 24
    blob = " ".join(json.dumps(r.json()) + str(dict(r.headers)) for r in seen)
    out, err = capfd.readouterr()
    for place, text in {"responses": blob, "log records": caplog.text, "stdout": out, "stderr": err}.items():
        assert sid not in text, place
    assert "bad id" not in blob  # a rejected value is not echoed back either


def test_the_ui_does_not_display_the_session_id(monkeypatch):
    seen = []
    monkeypatch.setattr("httpx.request", lambda m, u, **kw: seen.append(kw["headers"]) or SimpleNamespace(
        status_code=200, json=lambda: [], raise_for_status=lambda: None))
    at = AppTest.from_file(str(__import__("pathlib").Path(__file__).resolve().parent.parent / "ui" / "review.py"), default_timeout=30).run()
    sid = seen[0]["X-Session-Id"]
    shown = " ".join([m.value for m in at.markdown] + [c.value for c in at.caption] + [w.value for w in at.warning]
                     + [i.value for i in at.info] + [t.value for t in at.text_input] + [t.value for t in at.text_area])
    assert sid not in shown


def test_the_ui_forwards_the_proxy_client_address(monkeypatch):
    seen = []
    monkeypatch.setattr("httpx.request", lambda m, u, **kw: seen.append(kw["headers"]) or SimpleNamespace(
        status_code=200, json=lambda: [], raise_for_status=lambda: None))
    ui = str(__import__("pathlib").Path(__file__).resolve().parent.parent / "ui" / "review.py")
    AppTest.from_file(ui, default_timeout=30).run()
    assert "X-Client-IP" not in seen[0]  # no proxy header (a laptop, or the tests): nothing is sent
    import streamlit as st
    monkeypatch.setattr(type(st.context), "headers", property(lambda self: {"Fly-Client-IP": "203.0.113.50"}), raising=False)
    seen.clear()
    AppTest.from_file(ui, default_timeout=30).run()
    assert seen and seen[0].get("X-Client-IP") == "203.0.113.50"
