"""Step 6: HTTP API. Submit a claim, inspect it, record the human decision."""
import hashlib
import logging
import re
import sqlite3
import threading
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import chromadb
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from langgraph.checkpoint.sqlite import SqliteSaver
from pydantic import BaseModel

from app.agents.assess import assess_claim
from app.agents.extract import extract_claim
from app.agents.graph import Deps, build_graph
from app.agents.validate import load_register
from app.core.config import settings
from app.core import demo_cleanup
from app.core.errors import USER_MESSAGES, StepFailure
from app.core.ratelimit import SlidingWindow
from app.core.log import configure_logging, log_event
from app.core.llm import get_client
from app.rag.policy_index import build_index, clauses_for_claim
from app.agents.review import resolve_decision
from app.schemas.claim import Decision, HumanDecision


def default_graph():
    client, col = get_client(), build_index(chromadb.PersistentClient(path=".chroma"))
    deps = Deps(
        register=load_register(),
        extract=lambda text: extract_claim(text, client),
        retrieve=lambda c, product: clauses_for_claim(col, c.incident_description or "", product),
        assess=lambda c, r, cl: assess_claim(c, r, cl, client),
    )
    configure_logging()
    conn = sqlite3.connect(settings.checkpoint_db, check_same_thread=False, timeout=30)  # wait on locks
    conn.execute("PRAGMA journal_mode=WAL")  # readers do not block the writer
    saver = SqliteSaver(conn)
    return build_graph(deps, saver)


class NewClaim(BaseModel):
    text: str


def status_of(snap, active: bool = False) -> str:
    """failed | closed | awaiting_review | processing | interrupted.

    `interrupted`: the workflow is part-way through but nothing is running it any more
    (for example the server restarted mid-claim). It can be resumed with /retry.
    """
    v = snap.values
    if v.get("failure"):
        return "failed"
    if v.get("final"):
        return "closed"
    if snap.next == ("human_review",):
        return "awaiting_review"
    return "processing" if active else "interrupted"


def session_key(session_id: str) -> str:
    """What identifies a session inside claim ids, URLs and logs. The session id itself is never stored or logged:
    only this one-way hash is, so a leaked log line or URL cannot be replayed as a session."""
    return hashlib.sha256(("claimflow-session:" + session_id).encode()).hexdigest()[:24]


def create_app(graph=None) -> FastAPI:
    stop_cleanup = threading.Event()

    @asynccontextmanager
    async def lifespan(app):
        app.state.graph = graph or default_graph()
        if settings.demo_ttl_minutes:
            demo_cleanup.start(app.state.graph, settings.demo_ttl_minutes, settings.demo_cleanup_interval_s,
                               _active, lock_for, stop_cleanup)
        yield
        stop_cleanup.set()

    app = FastAPI(title="ClaimFlow AI", lifespan=lifespan)
    _locks: dict[str, threading.Lock] = {}
    _guard = threading.Lock()

    _active: set[str] = set()  # claims being processed by THIS process right now

    def lock_for(claim_id: str) -> threading.Lock:
        with _guard:
            return _locks.setdefault(claim_id, threading.Lock())

    def current_status(claim_id: str, snap) -> str:
        with _guard:
            return status_of(snap, claim_id in _active)

    @app.exception_handler(sqlite3.Error)
    async def storage_error(request, exc):
        log_event("storage_error", logging.ERROR, exception=type(exc).__name__, path=request.url.path)
        return JSONResponse({"error": "storage_error", "message": USER_MESSAGES["storage_error"]},
                            status_code=503, headers={"Retry-After": "10"})

    def cfg(claim_id):
        return {"configurable": {"thread_id": claim_id}}

    # ---- public-demo safeguards: all off unless the settings enable them (see app/core/config.py) ----
    SESSION_ID = re.compile(r"^[0-9a-f]{16,64}$")

    def session_of(request: Request) -> str | None:
        """SESSION_ISOLATION=1: the caller's session KEY (a hash of the X-Session-Id header). None when isolation is off."""
        if not settings.session_isolation:
            return None
        sid = request.headers.get("x-session-id", "")
        if not SESSION_ID.match(sid):
            raise HTTPException(400, "a valid X-Session-Id header is required")
        return session_key(sid)  # from here on only the hash is used

    def owned(skey: str | None, claim_id: str) -> bool:
        return skey is None or claim_id.startswith(skey + ".")  # a session's claim ids start with its key

    def own_claim(request: Request, claim_id: str) -> None:
        """A claim of another session answers 404, exactly like a claim that does not exist."""
        if not owned(session_of(request), claim_id):
            raise HTTPException(404, "claim not found")

    def thread_ids() -> list[str]:
        ids: list[str] = []
        for tup in app.state.graph.checkpointer.list(None):
            tid = tup.config["configurable"]["thread_id"]
            if tid not in ids:
                ids.append(tid)
        return ids

    @app.middleware("http")
    async def limit_request_size(request, call_next):
        limit = settings.max_request_bytes
        if limit and request.method in ("POST", "PUT", "PATCH"):
            n = request.headers.get("content-length")
            if n is None:
                return JSONResponse({"detail": "Content-Length is required"}, status_code=411)
            if not n.isdigit() or int(n) > limit:
                return JSONResponse({"detail": f"request body is limited to {limit} bytes"}, status_code=413)
        return await call_next(request)

    CLIENT_IP = re.compile(r"^[0-9a-fA-F:.]{3,45}$")
    _rl: dict[str, SlidingWindow] = {}

    def window(name: str, limit: int) -> SlidingWindow:
        if name not in _rl or _rl[name].limit != limit:  # settings may change between tests
            _rl[name] = SlidingWindow(limit)
        return _rl[name]

    @app.middleware("http")
    async def rate_limit(request, call_next):
        """Per-client and global limits (all off by default). The client is the address the UI forwards in
        X-Client-IP (the API is private, so only the UI sets it), else the direct peer. Keys are never logged."""
        s = settings
        if request.url.path != "/health" and (s.rate_limit_requests_per_minute or s.rate_limit_writes_per_minute
                                              or s.rate_limit_global_writes_per_minute):
            ip = request.headers.get("x-client-ip", "")
            who = ip if CLIENT_IP.match(ip) else (request.client.host if request.client else "unknown")
            checks = []
            if s.rate_limit_requests_per_minute:
                checks.append(window("req", s.rate_limit_requests_per_minute).allow(who))
            if request.method == "POST":
                if s.rate_limit_writes_per_minute:
                    checks.append(window("write", s.rate_limit_writes_per_minute).allow(who))
                if s.rate_limit_global_writes_per_minute:
                    checks.append(window("global", s.rate_limit_global_writes_per_minute).allow("*"))
            for ok, retry in checks:
                if not ok:
                    return JSONResponse({"detail": "too many requests; please slow down"}, status_code=429,
                                        headers={"Retry-After": str(retry)})
        return await call_next(request)

    def snapshot(claim_id):
        snap = app.state.graph.get_state(cfg(claim_id))
        if not snap.values:
            raise HTTPException(404, "claim not found")
        return snap

    @app.get("/health")
    def health():
        return {"status": "ok"}

    def failed_response(claim_id: str, f: StepFailure) -> JSONResponse:
        """Record a failed step on the claim and answer with an explicit failure (never a decision)."""
        now = datetime.now(timezone.utc).isoformat()
        failure = {"step": f.step, "kind": f.error.kind, "retryable": f.error.retryable,
                   "message": USER_MESSAGES.get(f.error.kind, USER_MESSAGES["internal_error"]), "at": now}
        entry = {"step": f.step, "at": now, "ms": f.ms, "summary": f"FAILED {f.error.kind}"}
        app.state.graph.update_state(cfg(claim_id), {"failure": failure, "audit": [entry]})
        headers = {"Retry-After": "30"} if f.error.retryable else {}
        return JSONResponse({"claim_id": claim_id, "status": "failed", "failure": failure},
                            status_code=503 if f.error.retryable else 500, headers=headers)

    def run(claim_id: str, graph_input):
        """Run (or resume) the workflow until it pauses for review or fails."""
        with _guard:
            _active.add(claim_id)
        try:
            app.state.graph.invoke(graph_input, cfg(claim_id))
        except StepFailure as f:
            return failed_response(claim_id, f)
        finally:
            with _guard:
                _active.discard(claim_id)
        snap = snapshot(claim_id)
        return {"claim_id": claim_id, "status": current_status(claim_id, snap),
                "assessment": snap.values["assessment"]}

    _admit = threading.Lock()  # claim admission is atomic: the count check and the reservation happen together
    _reserved: dict[str, str | None] = {}  # claim id -> session key, for claims admitted but not yet in the store

    def admit(skey: str | None, claim_id: str) -> bool:
        """Reserve a place for a new claim, or raise. A claim counts once: from the store when it is there,
        from the reservation until then. Concurrent submissions therefore cannot all pass the check."""
        if not (settings.max_total_claims or (skey and settings.max_claims_per_session)):
            return False
        with _admit:
            stored = set(thread_ids())
            pending = {cid: sk for cid, sk in _reserved.items() if cid not in stored}
            if settings.max_total_claims and len(stored) + len(pending) >= settings.max_total_claims:
                raise HTTPException(503, "the demo is full; please try again later", headers={"Retry-After": "600"})
            if skey and settings.max_claims_per_session:
                mine = sum(i.startswith(skey + ".") for i in stored) + sum(sk == skey for sk in pending.values())
                if mine >= settings.max_claims_per_session:
                    raise HTTPException(429, f"this demo allows {settings.max_claims_per_session} claims per session")
            _reserved[claim_id] = skey
            return True

    def release(claim_id: str) -> None:
        with _admit:
            _reserved.pop(claim_id, None)

    @app.post("/claims")
    def submit(request: Request, body: NewClaim):
        skey = session_of(request)
        if settings.max_claim_chars and len(body.text) > settings.max_claim_chars:
            raise HTTPException(413, f"claim text is limited to {settings.max_claim_chars} characters in this demo")
        claim_id = (f"{skey}." if skey else "") + str(uuid.uuid4())
        admitted = admit(skey, claim_id)
        try:
            return run(claim_id, {"claim_id": claim_id, "raw_text": body.text})
        finally:
            if admitted:
                release(claim_id)

    @app.post("/claims/{claim_id}/retry")
    def retry(request: Request, claim_id: str):
        """Resume a failed or interrupted claim at the step that failed. Bounded."""
        own_claim(request, claim_id)
        with lock_for(claim_id):
            snap = snapshot(claim_id)
            if current_status(claim_id, snap) not in ("failed", "interrupted"):
                raise HTTPException(409, "only failed or interrupted claims can be retried")
            used = snap.values.get("retries", 0)
            if used >= settings.max_claim_retries:
                raise HTTPException(409, f"retry limit reached ({settings.max_claim_retries}); "
                                         "needs operator attention")
            app.state.graph.update_state(cfg(claim_id), {"failure": None, "retries": used + 1})
            log_event("claim_retry", logging.INFO, claim_id=claim_id, retry=used + 1)
            return run(claim_id, None)  # None = resume from the saved checkpoint

    @app.get("/claims")
    def list_claims(request: Request, status: str | None = None, limit: int = 50):
        """Newest first. Reads thread ids from the checkpoint store (fine for an MVP;
        a real system would keep a claims table). With session isolation: only the caller's claims."""
        sid = session_of(request)
        out = []
        for tid in thread_ids():
            if not owned(sid, tid):
                continue
            snap = app.state.graph.get_state(cfg(tid))
            st_ = current_status(tid, snap)
            if status and st_ != status:
                continue
            v, ex, a = snap.values, snap.values.get("extracted", {}), snap.values.get("assessment", {})
            out.append({"claim_id": tid, "status": st_, "claimant": ex.get("claimant_name"),
                        "policy_number": ex.get("policy_number"), "amount": ex.get("claimed_amount"),
                        "ai_decision": a.get("decision"), "confidence": a.get("confidence"), "source": a.get("source"),
                        "flags": a.get("risk_flags", []), "final": v.get("final"),
                        "failure": v.get("failure")})
            if len(out) >= limit:
                break
        return out

    @app.get("/claims/{claim_id}")
    def get_claim(request: Request, claim_id: str):
        own_claim(request, claim_id)
        snap = snapshot(claim_id)
        return {"status": current_status(claim_id, snap), **snap.values}

    @app.post("/claims/{claim_id}/decision")
    def decide(request: Request, claim_id: str, decision: HumanDecision):
        own_claim(request, claim_id)
        # One finalisation at a time per claim; the status check happens inside the lock.
        # (Process-local: with several workers a database-level constraint is needed.)
        with lock_for(claim_id):
            snap = snapshot(claim_id)
            if current_status(claim_id, snap) != "awaiting_review":
                raise HTTPException(409, "claim is not awaiting review")
            a = snap.values["assessment"]
            try:  # dry run: reject an inconsistent decision before touching workflow state
                resolve_decision(decision, Decision(a["decision"]), a.get("confidence"), a.get("source"))
            except ValueError as e:
                raise HTTPException(422, str(e))
            app.state.graph.update_state(cfg(claim_id), {"human": decision.model_dump(mode="json")})
            app.state.graph.invoke(None, cfg(claim_id))
            return {"claim_id": claim_id, "status": "closed", **snapshot(claim_id).values["final"]}

    return app


app = create_app()
