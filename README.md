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
POST /claims {"text": "..."}              process a claim; 200 + awaiting_review, or 503/500 + status "failed" (an explicit failure, never a decision)
POST /claims/{id}/retry                   resume a failed or interrupted claim at the step that failed (bounded, default 3)
GET  /claims?status=awaiting_review       the reviewer queue (statuses: awaiting_review, closed, failed, interrupted, processing)
GET  /claims/{id}                         fields, assessment, audit trail
POST /claims/{id}/decision                {"action": "accept|override|refer", "reviewer": "...", "outcome": "covered|partial|not_covered" (override only), "justification": "..."}
```

Tests (no API key or cost, LLM calls are faked): `.venv/bin/python -m pytest`
Full evaluation (real LLM, about $0.50): `.venv/bin/python -m eval.run_all`
Retrieval only (free): `.venv/bin/python -m eval.retrieval_eval`

## Reliability and error handling

A technical failure is **never** turned into an insurance decision: it is stored on the claim as `status: failed` with a classified `failure` (step, kind, retryable, safe message) and no assessment. Failed claims cannot be finalised.

| Failure | Handled by | Outcome |
|---|---|---|
| Timeout, 429, 5xx/529, network error | The Anthropic SDK retries with exponential backoff + jitter and honours `Retry-After` (`LLM_MAX_RETRIES`, default 2; `LLM_TIMEOUT_S`, default 60 s instead of the SDK's 600 s). We do not add a second retry layer, because the attempts would multiply. | If it still fails: `failed`, retryable (HTTP 503 + `Retry-After`) |
| 401/403, 400/404/422 | Not retried (retrying cannot help) | `failed`, not retryable (HTTP 500): needs a configuration fix |
| Invalid structured output, missing tool call | Bounded content retry (2 attempts, the model is told what was wrong) | `failed` as `invalid_output`, never `needs_info` |
| Retrieval error (Chroma, I/O) | Up to 3 attempts, exponential backoff with full jitter | `failed` as `retrieval_failed`; the assessor never runs without policy evidence |
| SQLite busy or unavailable | 30 s busy timeout and WAL mode; API returns 503 `storage_error` | nothing is guessed |
| Bug / unexpected exception | Classified `internal_error`, not retryable, raw text never exposed | `failed` |

**Status codes and responses**

| Endpoint | Code | Meaning |
|---|---|---|
| `POST /claims` | 200 | processed, `status: awaiting_review`, with `assessment` |
| | 503 | a retryable step failure: `{"claim_id", "status": "failed", "failure": {step, kind, retryable, message, at}}` plus `Retry-After: 30` |
| | 500 | a non-retryable step failure (same body, no `Retry-After`) |
| | 503 `{"error": "storage_error"}` | database unavailable (`Retry-After: 10`) |
| `POST /claims/{id}/retry` | 200 / 503 / 500 | same as above, resumes at the failed step |
| | 409 | not failed or interrupted, retry limit reached, or the claim is currently being processed |
| | 404 | unknown claim |
| `POST /claims/{id}/decision` | 409 | claim is not `awaiting_review` (failed, interrupted, processing and closed claims cannot be decided) |

`failure.message` is a fixed text per `kind`; raw exception text is never returned.

**Guarantees, each covered by a test** ([tests/test_resilience_guarantees.py](tests/test_resilience_guarantees.py)): retry loops never exceed their limits (SDK attempts, content attempts, retrieval attempts, manual retries, even under concurrent requests); a failure never produces an assessment, final outcome or any decision value, and a failed claim cannot be finalised; the audit trail is append-only across failures, retries, restart and the final decision; secrets and claim text never reach logs or error responses (checked with exception messages that contain them); concurrent retries run the workflow exactly once.

**Recovery.** LangGraph keeps the state after the last completed step, so `POST /claims/{id}/retry` resumes at the failed step (completed steps, and their cost, are not repeated). Retries are bounded (`MAX_CLAIM_RETRIES`, default 3). A claim left half-done by a crash or restart is reported as `interrupted` and can be retried the same way. The UI shows failed claims in a "Needs attention" queue with a retry button.

**Logging.** One JSON line per event (`step_failed`, `llm_output_rejected`, `retrieval_retry`, `claim_retry`, `storage_error`) with the claim id, step, error kind and timings. Claim text, names and validation error values are never logged (tested). Settings are environment variables, e.g. `LLM_TIMEOUT_S=30`.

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
- **Retries are manual.** There is no background queue or automatic re-processing; a person or caller triggers `/retry`. There is no circuit breaker.
- **No manual-handling path for failed claims.** If the AI step cannot be recovered, the handler cannot finalise the claim without an AI recommendation (the extracted fields are shown, but the claim is not decidable).
- **Concurrency control is single-process.** The per-claim locks (finalisation and retry) and the set of "claims being processed" live in the API process. With several workers a database-level constraint is required.
- **Interrupted-claim detection is single-process.** A claim is "interrupted" if it is part-way through and this process is not running it. In a multi-worker deployment, a claim running in another worker would look interrupted and could be retried twice.
- **No input size limit.** `POST /claims` accepts text of any length, so one huge submission could cost a lot. A limit is planned with the input-validation work.
- **Duplicate LLM calls are possible.** The workflow checkpoints after a step completes. If the process dies, or the checkpoint write fails, after the LLM replied but before the checkpoint was saved, that step runs again on retry and is billed twice. Worst case per claim: each LLM step makes at most 2 content attempts x 3 HTTP attempts (1 + `LLM_MAX_RETRIES`), and a claim can be retried `MAX_CLAIM_RETRIES` times, so at most 12 + 3 x 6 = 30 requests across its life (failed HTTP requests are mostly not billed).
- **Simulated versus real failures.** Failure handling is verified at three levels: (1) fake exceptions in unit tests; (2) the real Anthropic SDK against a local stub server that returns 500/529/429/401/400 (the exact number of HTTP attempts is asserted); (3) the real Anthropic API, only for a 401 (invalid key) and an unreachable endpoint. A real 429, 5xx or timeout from Anthropic was never observed, only simulated.
- **Reviewer identity is unauthenticated.** `reviewer` is a free-text name or ID supplied by the client, so it is recorded but not verified. Authentication and roles are future work.

## Next

Query rewriting for large policies, PDF ingestion, a claims table, auth/roles, cost and latency dashboards, and a stricter rule for cost-sharing in the prompt.

Docs: [PRD](docs/prd.md) · [Architecture](docs/architecture.md) · [Design review](docs/review.md) · [Eval report](docs/eval-report.md)
