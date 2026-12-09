"""Step 6: HTTP API. Submit a claim, inspect it, record the human decision."""
import sqlite3
import threading
import uuid
from contextlib import asynccontextmanager

import chromadb
from fastapi import FastAPI, HTTPException
from langgraph.checkpoint.sqlite import SqliteSaver
from pydantic import BaseModel

from app.agents.assess import assess_claim
from app.agents.extract import extract_claim
from app.agents.graph import Deps, build_graph
from app.agents.validate import load_register
from app.core.config import settings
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
    saver = SqliteSaver(sqlite3.connect(settings.checkpoint_db, check_same_thread=False))
    return build_graph(deps, saver)


class NewClaim(BaseModel):
    text: str


def status_of(snap) -> str:
    if snap.next == ("human_review",):
        return "awaiting_review"
    return "closed" if snap.values.get("final") else "processing"


def create_app(graph=None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        app.state.graph = graph or default_graph()
        yield

    app = FastAPI(title="ClaimFlow AI", lifespan=lifespan)
    _locks: dict[str, threading.Lock] = {}
    _guard = threading.Lock()

    def lock_for(claim_id: str) -> threading.Lock:
        with _guard:
            return _locks.setdefault(claim_id, threading.Lock())

    def cfg(claim_id):
        return {"configurable": {"thread_id": claim_id}}

    def snapshot(claim_id):
        snap = app.state.graph.get_state(cfg(claim_id))
        if not snap.values:
            raise HTTPException(404, "claim not found")
        return snap

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.post("/claims")
    def submit(body: NewClaim):
        claim_id = str(uuid.uuid4())
        app.state.graph.invoke({"claim_id": claim_id, "raw_text": body.text}, cfg(claim_id))
        snap = snapshot(claim_id)
        return {"claim_id": claim_id, "status": status_of(snap),
                "assessment": snap.values["assessment"]}

    @app.get("/claims")
    def list_claims(status: str | None = None, limit: int = 50):
        """Newest first. Reads thread ids from the checkpoint store (fine for an MVP;
        a real system would keep a claims table)."""
        ids: list[str] = []
        for tup in app.state.graph.checkpointer.list(None):
            tid = tup.config["configurable"]["thread_id"]
            if tid not in ids:
                ids.append(tid)
        out = []
        for tid in ids:
            snap = app.state.graph.get_state(cfg(tid))
            st_ = status_of(snap)
            if status and st_ != status:
                continue
            v, ex, a = snap.values, snap.values.get("extracted", {}), snap.values.get("assessment", {})
            out.append({"claim_id": tid, "status": st_, "claimant": ex.get("claimant_name"),
                        "policy_number": ex.get("policy_number"), "amount": ex.get("claimed_amount"),
                        "ai_decision": a.get("decision"), "confidence": a.get("confidence"),
                        "flags": a.get("risk_flags", []), "final": v.get("final")})
            if len(out) >= limit:
                break
        return out

    @app.get("/claims/{claim_id}")
    def get_claim(claim_id: str):
        snap = snapshot(claim_id)
        return {"status": status_of(snap), **snap.values}

    @app.post("/claims/{claim_id}/decision")
    def decide(claim_id: str, decision: HumanDecision):
        # One finalisation at a time per claim; the status check happens inside the lock.
        # (Process-local: with several workers a database-level constraint is needed.)
        with lock_for(claim_id):
            snap = snapshot(claim_id)
            if status_of(snap) != "awaiting_review":
                raise HTTPException(409, "claim is not awaiting review")
            a = snap.values["assessment"]
            try:  # dry run: reject an inconsistent decision before touching workflow state
                resolve_decision(decision, Decision(a["decision"]), a.get("confidence"))
            except ValueError as e:
                raise HTTPException(422, str(e))
            app.state.graph.update_state(cfg(claim_id), {"human": decision.model_dump(mode="json")})
            app.state.graph.invoke(None, cfg(claim_id))
            return {"claim_id": claim_id, "status": "closed", **snapshot(claim_id).values["final"]}

    return app


app = create_app()
