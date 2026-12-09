"""Step 6: the claim workflow as a LangGraph graph with a human-approval pause.

extract -> validate -> (retrieve) -> assess -> [PAUSE] human_review

State holds plain dicts (not pydantic objects) so it serialises cleanly into the checkpoint.
"""
import operator
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Annotated, Callable, TypedDict

from langgraph.graph import END, START, StateGraph

from app.agents.review import resolve_decision
from app.agents.validate import validate_claim
from app.schemas.claim import (Assessment, Citation, Decision, ExtractedClaim,
                               HumanDecision, PolicyRecord, RuleResult)


class ClaimState(TypedDict, total=False):
    claim_id: str
    raw_text: str
    extracted: dict
    rules: dict
    clauses: list[dict]
    assessment: dict
    human: dict
    final: dict
    audit: Annotated[list[dict], operator.add]  # each node appends; nothing is overwritten


@dataclass
class Deps:
    """The graph's collaborators, injected so tests can swap in fakes."""

    register: dict[str, PolicyRecord]
    extract: Callable[[str], ExtractedClaim]
    retrieve: Callable[[ExtractedClaim, str], list[Citation]]  # (claim, product)
    assess: Callable[[ExtractedClaim, RuleResult, list[Citation]], Assessment]


def audited(step: str, fn):
    """Run a node, time it, and append an audit entry with a short summary."""
    def node(state: ClaimState) -> dict:
        t = time.perf_counter()
        update, summary = fn(state)
        entry = {"step": step, "at": datetime.now(timezone.utc).isoformat(),
                 "ms": round((time.perf_counter() - t) * 1000), "summary": summary}
        return {**update, "audit": [entry]}
    return node


def build_graph(deps: Deps, checkpointer):
    def extract(s):
        c = deps.extract(s["raw_text"])
        return {"extracted": c.model_dump(mode="json")}, f"policy={c.policy_number}"

    def validate(s):
        c = ExtractedClaim(**s["extracted"])
        r = validate_claim(c, deps.register, s["raw_text"])
        return {"rules": r.model_dump(mode="json")}, f"decision={r.decision} issues={len(r.issues)}"

    def retrieve(s):
        c = ExtractedClaim(**s["extracted"])
        pol = deps.register.get(c.policy_number or "")
        cl = deps.retrieve(c, pol.product) if pol else []
        return {"clauses": [x.model_dump() for x in cl]}, f"{len(cl)} clauses"

    def assess(s):
        a = deps.assess(ExtractedClaim(**s["extracted"]), RuleResult(**s["rules"]),
                        [Citation(**c) for c in s.get("clauses", [])])
        return {"assessment": a.model_dump(mode="json")}, f"{a.decision.value} ({a.confidence:.2f})"

    def human_review(s):
        # The only place a claim is finalised, and it needs a human decision in state.
        if s.get("final"):
            raise ValueError("claim is already finalised")
        if not s.get("human"):
            raise ValueError("a human decision is required to finalise a claim")
        a = s["assessment"]
        out = resolve_decision(HumanDecision(**s["human"]), Decision(a["decision"]), a.get("confidence"))
        return {"final": out}, f"{out['action']}: {out['outcome']}"

    def route(s) -> str:
        # A rule already settled the claim (e.g. expired policy): no need to search the policy.
        return "assess" if s["rules"]["decision"] else "retrieve"

    g = StateGraph(ClaimState)
    for name, fn in [("extract", extract), ("validate", validate), ("retrieve", retrieve),
                     ("assess", assess), ("human_review", human_review)]:
        g.add_node(name, audited(name, fn))
    g.add_edge(START, "extract")
    g.add_edge("extract", "validate")
    g.add_conditional_edges("validate", route, {"retrieve": "retrieve", "assess": "assess"})
    g.add_edge("retrieve", "assess")
    g.add_edge("assess", "human_review")
    g.add_edge("human_review", END)
    return g.compile(checkpointer=checkpointer, interrupt_before=["human_review"])
