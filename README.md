# ClaimFlow AI

An agentic motor-insurance claims assistant. It reads a claim, checks it against the policy, and **recommends** a decision with cited evidence. A human always makes the final call.

**Stack:** Python, LangGraph, Claude API (tool calls + Pydantic validation), Chroma (local embeddings), FastAPI, SQLite checkpoints, Streamlit.

## Status at a glance

| | What it covers |
|---|---|
| **Implemented** | extraction, deterministic rules that return verified facts, retrieval, an assessor with deterministic checks and a question filter, a human-review step (accept, override, refer), error handling with bounded retries, an audit trail, a reviewer UI |
| **Offline-tested** | 297 unit tests with no API key and no network, and an integrated smoke test (`tests/smoke/`, 31 checks) that drives the real Streamlit script against the real API with a **scripted fake model**. It uses Streamlit's test harness, **not a real browser** |
| **Previously evaluated** | only **other** implementations: the original MVP, the approved baseline (commit `db8f99a`) and an experimental design that was not adopted. See [eval/results/MANIFEST.md](eval/results/MANIFEST.md) |
| **Not evaluated** | **this implementation**: no measured accuracy, citation faithfulness, latency or cost, and no claim of improvement |
| **Known limitations** | listed below |
| **Future improvements** | see *Next* |

## How it works

```mermaid
flowchart LR
    U[Claim text] --> API[FastAPI]
    API --> E[Extract<br/>Claude + schema]
    E --> V[Validate<br/>deterministic rules -> facts]
    V -->|rule settles it<br/>expired / missing / mismatch / late| A
    V --> R[Retrieve<br/>Chroma: coverage + all exclusions]
    R --> A[Assess<br/>Claude + verified facts,<br/>then deterministic checks]
    A --> H[/Human review<br/>graph pauses here/]
    H -->|accept / override / refer| D[(SQLite checkpoint<br/>+ audit trail)]
    P[(Policy clauses)] --> R
```

| Step | What it does | Why |
|---|---|---|
| Extract | Claude fills a Pydantic schema; unknown fields stay `null` | Validated output, no guessing |
| Validate | Plain-Python rules against a policy register. They return **facts** (verified, missing, contradictory or unknown), each with a source and a method | Facts are not up for LLM debate; free and instant; the assessor is told what is already settled |
| Retrieve | Top coverage clauses + every exclusion/condition of the policy | Exclusions are never "similar" to an incident, but must always be checked |
| Assess | Claude decides from the extracted fields, the facts and the provided clauses only. Deterministic code then checks the answer and removes only questions about facts the rules already verified | Cannot cite a clause it was not given; an unsupported answer becomes `needs_info` for a human, never a decision |
| Human review | LangGraph interrupt, state saved in SQLite. Accept, override (explicit outcome + justification) or refer for investigation | AI never finalises; the original recommendation is always preserved; one finalisation per claim |

## Verified facts, questions and checks

The rules return six **facts** (required fields, policy found, vehicle matches, policy in force, reported in time, dates consistent). "Verified" means *checked by a rule*, not *true in the world*. The assessor receives them and returns structured questions, and a filter removes **only** questions the rules have already answered. Everything else, including every question about a contradiction, is kept. The model's confidence is shown as self-reported and uncalibrated, and is never used to decide anything. **The filter switches itself off whenever the claim contains a contradiction** (found by the rules or reported by the model), because a contradiction may mean a "verified" input is wrong. Claim-derived text is shown as plain text in the reviewer UI. That closes one specific rendering risk (a claim, or the model reading it, cannot inject an image, link, HTML or math into the reviewer's browser). It is **not** complete prompt-injection protection. **The deterministic citation checks verify structure and the *kind* of clause cited (presence, validity, role). They do not establish that a cited clause actually supports the conclusion; that semantic faithfulness has never been measured for this implementation.** Details, the fact register and what was deliberately deferred: [docs/architecture.md](docs/architecture.md).

> **This behaviour is unit-tested offline but has not been evaluated.** No result in this repository was produced by the current code. [eval/results/MANIFEST.md](eval/results/MANIFEST.md) lists which implementation produced each saved result.

## Results of the original MVP

> **These numbers belong to the original MVP (commit `4a393ff`, Step 7). They were not produced by the current code, which has not been evaluated.** A repeat run of the same assessment logic (commit `db8f99a`) later gave 40 of 40; the single misses move between runs (see [docs/evaluation-status.md](docs/evaluation-status.md)).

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
data/         policies, policy register, 40 labelled claims, data/eval/ (29 uncertainty claims, label corrections)
eval/         run_all, retrieval_eval, uncertainty_eval, adjusted_metrics, citation_metrics; eval/results/ + MANIFEST.md
docs/         PRD, architecture, review, eval report, evaluation-status, decisions, learning-roadmap, manual-review
```

## Limitations (honest)

- **Synthetic data, one author.** Scores show the pipeline works, not how it behaves on real claims. One eval run; LLM output can vary.
- **Known weakness: doubt about an exclusion.** For claim 33 (cost-shared lift, possible "hire or reward") the original MVP answered `covered` in one run and `needs_info` in another. The current code **cannot detect this deterministically**: the checks that would (a verdict for every exclusion) depend on the deferred verdict format. It is left to the model and the human reviewer.
- **Extraction gaps.** The extractor can drop who did what: in claim_30 "I crashed ... I had several drinks" became a passive summary, so the assessor asked who was driving. The policy register has no registration country, so clause E-3.7 ("outside the country of registration") cannot be checked from our data (claim_35). Neither is addressed.
- **The filter relies on the model's labels.** A question the model labels as being about a verified fact is removed, even if it was really about something else. It is never lost: removed questions stay on the assessment and are shown to the handler. Only the accepted answer's removals are kept (a rejected answer's are only counted in the log).
- **The UI was tested with Streamlit's headless test harness and an integrated smoke test, not in a real browser.** A headless Chrome attempt produced only Streamlit's loading placeholder, so layout, styling and real mouse interaction are unverified. The prompts were never run against the real model.
- **Not evaluated.** The current implementation has no evaluation results. Earlier experimental results exist, with their provenance, but they are not results of this code.
- **Design consideration: duplicated rule facts.** The rule facts are stored twice in a claim's saved state (once on the rules result and once on the assessment). It is harmless and keeps each record self-contained, but it enlarges the stored state. Left as is for now.
- **The question filter proves redundancy, not necessity.** It removes only questions about facts the rules verified. Whether any other question is *necessary* cannot be checked in code; such questions are kept and labelled.
- **Facts describe checks, not truth.** The incident date, for example, is stated by the claimant; "verified" means it was checked against the policy period.
- **Evaluation data has known defects.** A generator bug put the report date before the incident date in three evaluation claims, and one label (`h11`) is disputed. The files are preserved unchanged and documented in `data/eval/label_corrections.json`.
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

Evaluate the current implementation when budget allows (see [docs/evaluation-status.md](docs/evaluation-status.md)), then consider: the verdict format and a compact version of it, a corrected evaluation dataset, a registration country in the policy register, PDF ingestion, a claims table, and auth/roles.

Docs: [PRD](docs/prd.md) · [Architecture](docs/architecture.md) · [Design review](docs/review.md) · [Eval report (original MVP)](docs/eval-report.md) · [Evaluation status](docs/evaluation-status.md) · [Decisions](docs/decisions-d1-d7.md) · [Learning roadmap](docs/learning-roadmap.md) · [Manual review](docs/manual-review-claims.md)
