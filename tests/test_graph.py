"""Workflow tests with fake dependencies: no LLM, no cost."""
import sqlite3
from datetime import date

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.sqlite import SqliteSaver

from app.agents.graph import Deps, build_graph
from app.agents.validate import load_register
from app.main import create_app
from app.schemas.claim import Assessment, Citation, Decision, ExtractedClaim, RuleResult

REG = load_register()
GOOD = ExtractedClaim(policy_number="CMP-1001", claimant_name="Priya Nair", vehicle_reg=None,
                      incident_date="2026-03-12", report_date="2026-03-14", claimed_amount=2400)
GOOD.vehicle_reg = REG["CMP-1001"].vehicle_reg
EXPIRED = GOOD.model_copy(update={"policy_number": "CMP-1020", "vehicle_reg": REG["CMP-1020"].vehicle_reg,
                                  "incident_date": date(2026, 7, 4), "report_date": date(2026, 7, 5)})


def make_deps(claim, calls):
    def retrieve(c, product):
        calls.append("retrieve")
        return [Citation(clause_id="A-1.1", text="collision")]

    def assess(c, r, cl):
        calls.append("assess")
        if r.decision:
            return Assessment(decision=r.decision, reasoning="rule", confidence=1.0)
        return Assessment(decision=Decision.COVERED, reasoning="ok", confidence=0.9, citations=cl)

    return Deps(register=REG, extract=lambda t: claim, retrieve=retrieve, assess=assess)


def make_graph(claim, tmp_path, calls=None):
    db = sqlite3.connect(tmp_path / "cp.db", check_same_thread=False)
    return build_graph(make_deps(claim, [] if calls is None else calls), SqliteSaver(db))


def test_pauses_for_human_then_closes_on_approve(tmp_path):
    client = TestClient(create_app(make_graph(GOOD, tmp_path)))
    with client:
        r = client.post("/claims", json={"text": "x"}).json()
        assert r["status"] == "awaiting_review" and r["assessment"]["decision"] == "covered"
        d = client.post(f"/claims/{r['claim_id']}/decision", json={"action": "approve"}).json()
        assert d["status"] == "closed" and d["decision"] == "covered" and not d["overridden"]
        audit = [a["step"] for a in client.get(f"/claims/{r['claim_id']}").json()["audit"]]
        assert audit == ["extract", "validate", "retrieve", "assess", "human_review"]


def test_rule_settled_claim_skips_retrieval(tmp_path):
    calls = []
    client = TestClient(create_app(make_graph(EXPIRED, tmp_path, calls)))
    with client:
        r = client.post("/claims", json={"text": "x"}).json()
        assert r["assessment"]["decision"] == "not_covered" and "retrieve" not in calls


def test_edit_overrides_and_requires_a_decision(tmp_path):
    client = TestClient(create_app(make_graph(GOOD, tmp_path)))
    with client:
        cid = client.post("/claims", json={"text": "x"}).json()["claim_id"]
        assert client.post(f"/claims/{cid}/decision", json={"action": "edit"}).status_code == 422
        d = client.post(f"/claims/{cid}/decision",
                        json={"action": "edit", "final_decision": "partial", "note": "excess"}).json()
        assert d["decision"] == "partial" and d["overridden"] and d["ai_decision"] == "covered"


def test_cannot_decide_twice_and_unknown_claim_404(tmp_path):
    client = TestClient(create_app(make_graph(GOOD, tmp_path)))
    with client:
        cid = client.post("/claims", json={"text": "x"}).json()["claim_id"]
        client.post(f"/claims/{cid}/decision", json={"action": "approve"})
        assert client.post(f"/claims/{cid}/decision", json={"action": "approve"}).status_code == 409
        assert client.get("/claims/nope").status_code == 404


def test_paused_claim_survives_a_restart(tmp_path):
    g1 = make_graph(GOOD, tmp_path)
    cfg = {"configurable": {"thread_id": "t1"}}
    g1.invoke({"claim_id": "t1", "raw_text": "x"}, cfg)
    g2 = make_graph(GOOD, tmp_path)  # a brand-new graph and connection on the same db file
    assert g2.get_state(cfg).next == ("human_review",)


def test_list_claims_filters_by_status(tmp_path):
    client = TestClient(create_app(make_graph(GOOD, tmp_path)))
    with client:
        a = client.post("/claims", json={"text": "x"}).json()["claim_id"]
        b = client.post("/claims", json={"text": "x"}).json()["claim_id"]
        assert {c["claim_id"] for c in client.get("/claims").json()} == {a, b}
        client.post(f"/claims/{a}/decision", json={"action": "approve"})
        waiting = client.get("/claims", params={"status": "awaiting_review"}).json()
        assert [c["claim_id"] for c in waiting] == [b]
        assert waiting[0]["ai_decision"] == "covered"
        assert client.get("/claims", params={"status": "closed"}).json()[0]["final"]["action"] == "approve"
