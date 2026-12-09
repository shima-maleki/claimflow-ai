"""Human-in-the-loop rules: explicit overrides, justification, preservation, no double finalisation."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.core.errors import StepFailure
from app.schemas.claim import ExtractedClaim
from tests.test_graph import EXPIRED, GOOD, make_graph
from app.main import create_app

WHY = "Photos show the damage is pre-existing, so we override the recommendation."


@pytest.fixture
def covered(tmp_path):  # AI recommends: covered
    with TestClient(create_app(make_graph(GOOD, tmp_path))) as c:
        yield c, c.post("/claims", json={"text": "x"}).json()["claim_id"]


def decide(client, cid, **body):
    return client.post(f"/claims/{cid}/decision", json=body)


def test_accept_records_reviewer_timestamp_and_ai_recommendation(covered):
    c, cid = covered
    d = decide(c, cid, action="accept", reviewer="ann").json()
    assert d["outcome"] == "covered" and d["ai_decision"] == "covered" and not d["overridden"]
    assert d["reviewer"] == "ann" and d["decided_at"] and d["ai_confidence"] == 0.9


def test_override_needs_explicit_outcome_and_justification(covered):
    c, cid = covered
    assert decide(c, cid, action="override", reviewer="ann", justification=WHY).status_code == 422
    assert decide(c, cid, action="override", reviewer="ann", outcome="not_covered").status_code == 422
    assert decide(c, cid, action="override", reviewer="ann", outcome="not_covered", justification="no").status_code == 422
    assert decide(c, cid, action="override", reviewer="ann", outcome="not_covered",
                  justification="x " * 3).status_code == 422  # too short to be meaningful
    assert c.get(f"/claims/{cid}").json()["status"] == "awaiting_review"  # still open after rejections


def test_override_must_differ_from_the_ai_and_cannot_be_referred(covered):
    c, cid = covered
    r = decide(c, cid, action="override", reviewer="ann", outcome="covered", justification=WHY)
    assert r.status_code == 422 and "differ" in r.json()["detail"]
    assert decide(c, cid, action="override", reviewer="ann", outcome="referred", justification=WHY).status_code == 422


def test_override_preserves_the_original_ai_assessment(covered):
    c, cid = covered
    d = decide(c, cid, action="override", reviewer="ann", outcome="not_covered", justification=WHY).json()
    assert d["outcome"] == "not_covered" and d["overridden"] and d["justification"] == WHY
    state = c.get(f"/claims/{cid}").json()
    assert state["assessment"]["decision"] == "covered"  # never overwritten
    assert state["final"]["ai_decision"] == "covered"


def test_refer_returns_claim_for_investigation(covered):
    c, cid = covered
    assert decide(c, cid, action="refer", reviewer="ann").status_code == 422  # must say what is needed
    d = decide(c, cid, action="refer", reviewer="ann",
               justification="Need the garage invoice and police report first.").json()
    assert d["outcome"] == "referred" and d["overridden"]  # AI said covered, human sent it back


def test_accepting_a_needs_info_recommendation_means_referred_not_an_override(tmp_path):
    with TestClient(create_app(make_graph(ExtractedClaim(claimant_name="X"), tmp_path))) as c:
        cid = c.post("/claims", json={"text": "x"}).json()["claim_id"]
        d = decide(c, cid, action="accept", reviewer="ann").json()
        assert d["ai_decision"] == "needs_info" and d["outcome"] == "referred" and not d["overridden"]


def test_old_or_inconsistent_actions_are_rejected(covered):
    c, cid = covered
    for body in ({"action": "approve", "reviewer": "a"}, {"action": "reject", "reviewer": "a"},
                 {"action": "edit", "reviewer": "a"}, {"action": "accept"},
                 {"action": "accept", "reviewer": "a", "outcome": "covered"}):
        assert c.post(f"/claims/{cid}/decision", json=body).status_code == 422, body


def test_cannot_finalise_twice(covered):
    c, cid = covered
    assert decide(c, cid, action="accept", reviewer="ann").status_code == 200
    assert decide(c, cid, action="accept", reviewer="bob").status_code == 409
    assert c.get(f"/claims/{cid}").json()["final"]["reviewer"] == "ann"


def test_concurrent_finalisation_has_exactly_one_winner(covered):
    c, cid = covered
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda i: decide(c, cid, action="accept", reviewer=f"r{i}").status_code, range(8)))
    assert sorted(codes) == [200] + [409] * 7


def test_ai_cannot_finalise_without_a_human_decision(tmp_path):
    g = make_graph(GOOD, tmp_path)
    cfg = {"configurable": {"thread_id": "t"}}
    g.invoke({"claim_id": "t", "raw_text": "x"}, cfg)
    with pytest.raises(StepFailure) as e:
        g.invoke(None, cfg)  # try to resume the workflow without any human input
    assert "human decision is required" in str(e.value.__cause__)
    assert not g.get_state(cfg).values.get("final")
    assert g.get_state(cfg).next == ("human_review",)


def test_rule_settled_claim_also_needs_a_human(tmp_path):
    with TestClient(create_app(make_graph(EXPIRED, tmp_path))) as c:
        r = c.post("/claims", json={"text": "x"}).json()
        assert r["assessment"]["decision"] == "not_covered" and r["status"] == "awaiting_review"


@pytest.mark.parametrize("body", [
    {"action": "accept", "reviewer": "ann"},
    {"action": "override", "reviewer": "ann", "outcome": "not_covered", "justification": WHY},
    {"action": "refer", "reviewer": "ann", "justification": "Need the garage invoice and police report."},
])
def test_every_action_preserves_ai_assessment_and_audit_history(covered, body):
    c, cid = covered
    before = c.get(f"/claims/{cid}").json()
    assert decide(c, cid, **body).status_code == 200
    after = c.get(f"/claims/{cid}").json()
    assert after["assessment"] == before["assessment"]  # recommendation untouched
    assert after["audit"][:4] == before["audit"]  # earlier audit entries identical
    assert [e["step"] for e in after["audit"]] == ["extract", "validate", "retrieve", "assess", "human_review"]
    assert after["final"]["ai_decision"] == before["assessment"]["decision"]
    assert after["human"]["action"] == body["action"]  # the raw human input is kept too


def test_unknown_claim_returns_404(covered):
    c, _ = covered
    assert c.get("/claims/nope").status_code == 404
    assert decide(c, "nope", action="accept", reviewer="ann").status_code == 404
