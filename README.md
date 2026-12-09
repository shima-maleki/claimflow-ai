# ClaimFlow AI

An agentic motor-insurance claims assistant. It reads a claim, checks it against the policy, and **recommends** a decision with cited evidence. A human always makes the final call.

**Stack:** Python, LangGraph, Claude API (tool calls + Pydantic validation), Chroma (local embeddings), FastAPI, SQLite checkpoints, Streamlit.

## How it works

```mermaid
flowchart LR
    U[Claim text] --> API[FastAPI]
    API --> E[Extract<br/>Claude + schema]
    E --> V[Validate<br/>deterministic rules]
    V -->|rule settles it<br/>expired / missing / mismatch / late| A
    V --> R[Retrieve<br/>Chroma: coverage + all exclusions]
    R --> A[Assess<br/>Claude, cited clauses only]
    A --> H[/Human review<br/>graph pauses here/]
    H -->|accept / override / refer| D[(SQLite checkpoint<br/>+ audit trail)]
    P[(Policy clauses)] --> R
```

| Step | What it does | Why |
|---|---|---|
| Extract | Claude fills a Pydantic schema; unknown fields stay `null` | Validated output, no guessing |
| Validate | Plain-Python rules against a policy register | Facts are not up for LLM debate; free and instant |
| Retrieve | Top coverage clauses + every exclusion/condition of the policy | Exclusions are never "similar" to an incident, but must always be checked |
| Assess | Claude decides from the extracted fields and provided clauses only | Cannot cite a clause it was not given (guardrail + retry) |
| Human review | LangGraph interrupt, state saved in SQLite. Accept, override (explicit outcome + justification) or refer for investigation | AI never finalises; the original recommendation is always preserved; one finalisation per claim |

## Results

Synthetic, labelled data: 5 policies, 40 claims (clean cases plus 10 hard ones with typos, OCR noise, boundaries and ambiguity). Full report: [docs/eval-report.md](docs/eval-report.md).

| Metric | Result | Target |
|---|---|---|
| Field extraction accuracy | 100% | ≥ 90% |
| Decision accuracy | 97.5% (39/40) | ≥ 80% |
| Decisions with a policy citation | 100% | 100% |
| Latency (avg / p95) | 5.2 s / 7.2 s | < 30 s |
| Cost per claim | $0.012 | < $0.10 |

Retrieval alone: top-5 similarity gave 78% recall; adding "always attach exclusions and conditions" gave 99%.

## Quick start

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
echo "ANTHROPIC_API_KEY=your-key" > .env          # git-ignored
.venv/bin/uvicorn app.main:app --port 8000        # API
.venv/bin/streamlit run ui/review.py              # reviewer UI (second terminal)
```

Or `docker compose up` (UI on :8501, API on :8000; see Limitations).

```
POST /claims {"text": "..."}              process a claim, pauses for review
GET  /claims?status=awaiting_review       the reviewer queue
GET  /claims/{id}                         fields, assessment, audit trail
POST /claims/{id}/decision                {"action": "accept|override|refer", "reviewer": "...", "outcome": "covered|partial|not_covered" (override only), "justification": "..."}
```

Tests (no API key or cost, LLM calls are faked): `.venv/bin/python -m pytest`
Full evaluation (real LLM, about $0.50): `.venv/bin/python -m eval.run_all`
Retrieval only (free): `.venv/bin/python -m eval.retrieval_eval`

## Repo map

```
app/schemas   data contracts (claim, assessment, human decision)
app/agents    extract, validate, assess, graph (LangGraph)
app/rag       clause parsing, Chroma index, retrieval
app/main.py   FastAPI          ui/review.py   Streamlit reviewer screen
data/         policies, policy register, 40 labelled claims
eval/         run_all (report), retrieval_eval        docs/  PRD, architecture, review, eval report
```

## Limitations (honest)

- **Synthetic data, one author.** Scores show the pipeline works, not how it behaves on real claims. One eval run; LLM output can vary.
- **Known miss:** claim 33 (cost-shared lift, possible "hire or reward") was judged `covered`; the label says a human should decide.
- **Retrieval at this scale is easy:** the assessor sees about 13 clauses, near the whole policy. Real 50-page policies need query rewriting and reranking.
- **Text input only.** No PDF/OCR ingestion. No authentication or multi-tenancy (out of scope by design).
- **Prompt-injection defence is layered but not proven:** schema-constrained output, the assessor never sees raw claim text, and a regex scan. It handled the injected test claim; a determined attacker is untested.
- **Docker files are not build-tested** in this repo's author environment (daemon was off); compose syntax validates.
- Claim listing reads the checkpoint store; a real system would keep a claims table.
- **Referred claims cannot be reopened yet.** `refer` closes the claim with outcome `referred`; there is no endpoint to attach new information and re-run the assessment. Reopening is planned with the claims table.
- **Locking is single-process.** The per-claim lock that prevents double finalisation lives in the API process. With several workers a database-level unique constraint is required.
- **Reviewer identity is unauthenticated.** `reviewer` is a free-text name or ID supplied by the client, so it is recorded but not verified. Authentication and roles are future work.

## Next

Query rewriting for large policies, PDF ingestion, a claims table, auth/roles, cost and latency dashboards, and a stricter rule for cost-sharing in the prompt.

Docs: [PRD](docs/prd.md) · [Architecture](docs/architecture.md) · [Design review](docs/review.md) · [Eval report](docs/eval-report.md)
