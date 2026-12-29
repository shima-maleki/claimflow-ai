"""The REAL API, workflow, SQLite checkpoints, assessor, filter and checks, with a SCRIPTED fake model.
No Anthropic key and no network: the claim text selects a canned model answer. Run from the repo root:
    python tests/smoke/smoke_server.py 8791
"""
import os, sqlite3, sys, tempfile
from datetime import date, timedelta
from types import SimpleNamespace

ROOT = str(__import__("pathlib").Path(__file__).resolve().parents[2])  # the repository root
sys.path.insert(0, ROOT); os.chdir(ROOT)
import anthropic, httpx, uvicorn
from langgraph.checkpoint.sqlite import SqliteSaver

from app.agents.assess import assess_claim
from app.agents.graph import Deps, build_graph
from app.agents.validate import load_register
from app.main import create_app
from app.rag.policy_index import clause_citations
from app.schemas.claim import ExtractedClaim

REG = load_register(); POL = REG["CMP-1001"]; INC = date(2026, 5, 20)
ALL = clause_citations()
CLAUSES = [ALL[k] for k in ("A-1.1", "A-2.2", "A-2.3", "A-2.4", "A-3.1", "A-3.6")]


def extract(text):  # a canned "extractor": the text picks a scenario
    base = dict(policy_number=POL.policy_number, vehicle_reg=POL.vehicle_reg, incident_date=INC,
                report_date=INC + timedelta(days=1), claimed_amount=900.0, incident_description=text, claimant_name="Smoke Tester")
    if "EXPIRED" in text: base.update(incident_date=date(2027, 3, 1), report_date=date(2027, 3, 2))
    if "DATES" in text: base.update(report_date=INC - timedelta(days=2))
    return ExtractedClaim(**base)


def answer(text):
    q = lambda question, kind="other", **k: {"question": question, "kind": kind, **k}
    if "NOISE" in text:
        return {"decision": "needs_info", "reasoning": "The lift may be paid work.", "cited_clause_ids": ["A-3.6"], "confidence": 0.8,
                "missing_information": [q("Please confirm the policy period.", "fact", fact_key="policy_in_force"),
                                        q("Was the lift paid work?", "exclusion", clause_id="A-3.6")]}
    if "DATES" in text:
        return {"decision": "needs_info", "reasoning": "The dates contradict each other.", "cited_clause_ids": [], "confidence": 0.7,
                "contradictions": ['"reported 18 May" vs "incident 20 May"'],
                "missing_information": [q("Please confirm the policy period.", "fact", fact_key="policy_in_force"),
                                        q("Which date is correct?", "fact", fact_key="dates_consistent")]}
    if "BADROLE" in text:
        return {"decision": "covered", "reasoning": "Covered.", "cited_clause_ids": ["A-2.2"], "confidence": 0.9}
    return {"decision": "covered", "reasoning": "Accidental collision.", "cited_clause_ids": ["A-1.1", "A-2.2"], "confidence": 0.9}


FAILED_ONCE = {"done": False}


def create(**kw):
    text = kw["messages"][0]["content"] if isinstance(kw["messages"][0]["content"], str) else ""
    if "FAIL" in text and not FAILED_ONCE["done"]:
        FAILED_ONCE["done"] = True
        raise anthropic.RateLimitError("rate limited", response=httpx.Response(429, request=httpx.Request("POST", "https://x")), body=None)
    return SimpleNamespace(content=[SimpleNamespace(type="tool_use", id="t", input=answer(text))])


model = SimpleNamespace(messages=SimpleNamespace(create=create))
deps = Deps(register=REG, extract=extract, retrieve=lambda c, product: CLAUSES,
            assess=lambda c, r, cl: assess_claim(c, r, cl, model), sleep=lambda d: None)
# SMOKE_DB / SMOKE_HOST let a container keep its state on a volume and listen on all interfaces; the defaults are unchanged.
db = sqlite3.connect(os.environ.get("SMOKE_DB") or os.path.join(tempfile.mkdtemp(), "smoke.db"), check_same_thread=False)
uvicorn.run(create_app(build_graph(deps, SqliteSaver(db))), host=os.environ.get("SMOKE_HOST", "127.0.0.1"), port=int(sys.argv[1]), log_level="warning")
