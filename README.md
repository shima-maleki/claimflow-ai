# ClaimFlow AI

Agentic motor-insurance claims assessment with human-in-the-loop approval.
See [docs/prd.md](docs/prd.md), [docs/architecture.md](docs/architecture.md), [docs/review.md](docs/review.md).

## Progress
- [x] Step 0: PRD, architecture, review
- [x] Step 1: schemas + synthetic data (5 policies, 30 labelled claims, policy register)
- [ ] Step 2: extraction
- [ ] Step 3: validation and rules
- [ ] Step 4: policy RAG
- [ ] Step 5: assessment
- [ ] Step 6: graph + human review
- [ ] Step 7: evaluation
- [ ] Step 8: UI and deploy

## Run tests
```
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m pytest
```
