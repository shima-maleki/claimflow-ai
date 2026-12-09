# ClaimFlow AI

Agentic motor-insurance claims assessment with human-in-the-loop approval.
See [docs/prd.md](docs/prd.md), [docs/architecture.md](docs/architecture.md), [docs/review.md](docs/review.md).

## Progress
- [x] Step 0: PRD, architecture, review
- [x] Step 1: schemas + synthetic data (5 policies, 30 labelled claims, policy register)
- [x] Step 2: extraction (100% field accuracy on 30 synthetic claims)
- [x] Step 3: validation and rules (deterministic, 6 tests across all 30 claims)
- [x] Step 4: policy RAG (baseline: recall@5 78%, any-right-clause@3 89%; see eval/retrieval_eval.py)
- [x] Step 5: assessment (30/30 decisions, 30/30 flags, avg 4.9s/claim on synthetic data; retrieval v2 recall 98%)
- [x] Step 6: LangGraph workflow + FastAPI + human review (SQLite checkpoint, audit trail)
- [ ] Step 7: evaluation
- [ ] Step 8: UI and deploy

## Setup
Create `.env` with `ANTHROPIC_API_KEY=...` (git-ignored).

## Evaluate extraction
```
.venv/bin/python -m eval.extraction_eval
```

## Evaluate retrieval
```
.venv/bin/python -m eval.retrieval_eval
```

## Evaluate end to end
```
.venv/bin/python -m eval.decision_eval
```

## Run the API
```
.venv/bin/uvicorn app.main:app --reload
# POST /claims {"text": "..."}  ->  GET /claims/{id}  ->  POST /claims/{id}/decision
```

## Run tests
```
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m pytest
```
