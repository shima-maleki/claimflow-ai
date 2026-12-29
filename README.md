# ClaimFlow AI

[![tests](https://github.com/shima-maleki/claimflow-ai/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/shima-maleki/claimflow-ai/actions/workflows/ci.yml?query=branch%3Amain)
![python](https://img.shields.io/badge/python-3.13-blue)

**An AI assistant for motor-insurance claims that recommends a decision with cited evidence, and never decides on its own.**

## The problem

Motor-claims handlers read unstructured documents, look up policy wording by hand and decide coverage. It is slow, inconsistent and hard to audit.

## The solution

ClaimFlow AI reads a claim, runs deterministic checks, retrieves the relevant policy clauses and **recommends** a decision (covered, partial, not covered, or needs information) with cited evidence. A human then accepts it, overrides it with a justification, or refers it for investigation. Every step is recorded in an audit trail.

**Stack:** Python, LangGraph, Claude API (tool calls + Pydantic validation), ChromaDB (local embeddings), FastAPI, SQLite checkpoints, Streamlit, Docker, GitHub Actions.

## Main engineering features

- **Deterministic rules before the LLM.** Six facts (verified, missing, contradictory or unknown), each with an explicit source and validation method. A rule can settle a claim with no model call at all.
- **Human oversight by design.** Accept, override or refer. An override needs an explicit outcome and a justification. The AI recommendation, reviewer and timestamp are preserved, and a claim can be finalised only once.
- **Evidence-based assessment.** Clause-level retrieval that always attaches every exclusion and condition, and structural citation checks (presence, validity and the kind of clause cited; see the limits below).
- **Safe question handling.** Only questions the rules have already answered are removed. Nothing is removed when the claim contains a contradiction, and removed questions stay visible to the handler.
- **Reliable failure handling.** Classified failures, bounded retries, and resume at the failed step. A technical failure is never turned into a coverage decision.
- **Tested offline.** 297 unit tests that need no API key, CI on every push, and an offline demo with a scripted model.
- **Honest evaluation records.** The historical evaluation results carry their provenance and a SHA-256 checksum (a manifest, checked by a test), original and post-hoc numbers are kept apart, and disputed labels are documented, not edited.

## What this project demonstrates

Each row is something a reviewer can check in the code or the docs, not a claim about model quality.

| Capability | Evidence in this repo |
|---|---|
| **Designing an agentic workflow with a human in control** | A LangGraph pipeline with a pause for review, resumable SQLite checkpoints, and accept / override / refer with an audit trail ([architecture](docs/architecture.md), [`ui/review.py`](ui/review.py)). |
| **Not trusting the LLM blindly** | Deterministic rules run first and can decide alone. Model output must pass structural checks (cited clauses exist, have the right role, questions are linked) before a person sees it ([`app/agents/validate.py`](app/agents/validate.py), [`app/agents/verify.py`](app/agents/verify.py)). |
| **Separating failure types** | A technical failure never becomes a coverage decision. A failed check falls back to `needs_info` with a visible flag, and the ownership of retries (SDK, content, I/O, manual) is explicit ([`app/core/llm.py`](app/core/llm.py)). |
| **Honest evaluation practice** | The historical evaluation results in `eval/results/` have provenance and SHA-256 checksums in a manifest, checked by a test (newer evidence files are not in it). Original and post-hoc numbers are kept apart, a disputed label is documented rather than edited, and a data-generator bug is disclosed ([evaluation status](docs/evaluation-status.md), [manifest](eval/results/MANIFEST.md)). |
| **Making and recording trade-offs** | Seven written design decisions with the options considered, including what was deferred and why ([decisions D1 to D7](docs/decisions-d1-d7.md)). |
| **Testing without paying for a model** | 297 offline tests, a network guard that allows only localhost, per-commit checks in a clean environment, and an end-to-end demo on a scripted model ([smoke tests](tests/smoke/README.md)). |
| **Finding and fixing my own defects** | A final review found that the question filter could hide a contradiction and that the UI rendered claim text as Markdown. Both are fixed and covered by tests. An earlier CI failure (tests that secretly needed an API key) was also found and fixed. |
| **Knowing the limits** | A long, specific limitations list, with the most important points at the top of this page. |

## Evidence you can check

| What | Result | Where |
|---|---|---|
| **Offline tests** | 445 pass with no API key and no network; CI runs them on every push | badge above, [`tests/`](tests/) |
| **Retrieval (local, free)** | Recall@1 / @3 / @5 = **51% / 70% / 78%** for similarity alone; separately, **96% recall** for the app's combined method, which passes about **13.1 clauses** per claim (so it is *not* a Recall@5). 37 synthetic claims, `main` at `f6a8120`. This is an easy test (about 13 clauses per claim); see its limits | [docs/verification.md](docs/verification.md), [raw output](docs/evidence/retrieval_main_f6a8120.txt) |
| **Docker** | Both images build; `/health` and `/claims` return 200; the UI container reaches the API. No claim was processed and no key was used | [docs/verification.md](docs/verification.md#2-docker-build-and-runtime-no-api-calls) |
| **Offline end-to-end demo** | 36 checks drive the real API, workflow, rules and UI on a **scripted** model | [Quick start](#3-try-the-offline-demo-scripted-model) |
| **Original MVP results** | Single run of the first version, **not this code**. Preserved with provenance and checksums in the manifest | [results below](#results-of-the-original-mvp-not-this-implementation), [manifest](eval/results/MANIFEST.md) |
| **Real-model evaluation of this code** | **None.** Paused by an API spending cap until 2027-01-01 | [docs/evaluation-status.md](docs/evaluation-status.md) |
| **Public-demo safeguards** | session isolation, scripted-model banner, input, rate and claim limits (held under 40 parallel requests), 60-minute cleanup, private backend, non-root image with the model baked in. Verified in containers and in real Chrome (15/15). **Not deployed** | [docs/deployment-plan.md](docs/deployment-plan.md), [docs/verification.md](docs/verification.md#6-pre-deployment-hardening-2026-12-29) |
| **Dependency and image scans** | `pip-audit` and Trivy run once; open findings listed with whether they apply (none fixed upstream for Chroma server, orjson and the Debian base) | [docs/security-and-scalability.md](docs/security-and-scalability.md) |
| **Hosting plan** | Fly.io configuration prepared, **not deployed**; about $4.3 a month typical, $7.4 if both machines run all month; no hard spending cap exists; `fly.*.toml` validated locally with flyctl | [docs/deployment-fly.md](docs/deployment-fly.md) |
| **Security and scalability** | What exists, what does not, what production would need | [docs/security-and-scalability.md](docs/security-and-scalability.md) |

> **Read this first.** This implementation has **not been evaluated**: there is no measured accuracy, citation faithfulness, latency or cost, and no claim of improvement. A confident `covered` that hides an arguable exclusion cannot be caught deterministically. The UI was checked in real Chrome only against the scripted model, and the prompts were never run against the real model. There is no authentication, locking is single-process, there is no input-size limit unless configured, and Docker was verified only with the scripted model (never with a real key). Full list: [Limitations](#limitations-honest).

## Quick start

**Prerequisites:** Python 3.13 (the version CI uses) and git. **No API key is needed** for the tests or the offline demo.

### 1. Install

```bash
git clone https://github.com/shima-maleki/claimflow-ai.git
cd claimflow-ai
python3 -m venv .venv
source .venv/bin/activate                  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Run the tests (offline)

```bash
python -m pytest -q
```

445 tests, no API key, no external calls. The first run downloads a small local embedding model (about 80 MB) once; after that nothing needs the network.

### 3. Try the offline demo (scripted model)

> **The model in this demo is SCRIPTED, not Claude.** A small fake returns canned answers chosen by a keyword in the text you type. Everything else is real: the FastAPI app, the workflow, the SQLite checkpoints, the rules, the question filter, the deterministic checks and the Streamlit screen. **Nothing you see here is a result from a real model, and none of it measures accuracy.** The sample-claim dropdown is not meaningful in this demo; type one of the texts below.

Open two terminals in the repository, each with the virtual environment active.

```bash
# Terminal 1: the real API on a scripted model (no key, no network)
python tests/smoke/smoke_server.py 8791

# Terminal 2: the real reviewer screen
API_URL=http://127.0.0.1:8791 python -m streamlit run ui/review.py
```

Then open http://localhost:8501 and paste one of these into **Claim text**, then press **Process claim**:

| Type this | What the scripted model and the real checks do |
|---|---|
| `NOISE: gave a colleague a lift, a car hit us.` | `needs_info`. One legitimate question is asked; one redundant question (about a fact the rules verified) is not asked but is listed under *Questions not asked*. |
| `DATES: the report is dated before the incident.` | A contradiction found by the rules is shown, and **no** question is removed. |
| `CLEAR: rear-ended at a junction.` | `covered`. Try **Override** with an empty justification, then with a real one. |
| `BADROLE: collision damage.` | The scripted answer fails the deterministic checks, so the screen says it is **not a recommendation** and hands the claim to a human. |
| `EXPIRED: the policy had ended.` | Decided by the rules alone, with no model call, so no confidence is shown. |
| `FAIL: rear-ended at a junction.` | A technical failure (shown as such, never as a decision). Press **Retry processing**. This fails **once per server start**; restart terminal 1 to see it again. |

Stop both with `Ctrl+C`. To check it without a browser, run `API_URL=http://127.0.0.1:8791 python tests/smoke/smoke_ui.py` while terminal 1 is running (36 checks; it uses Streamlit's headless test harness; a separate real-Chrome check is `tests/smoke/browser_check.py`). More detail: [tests/smoke/README.md](tests/smoke/README.md).

### 4. Run against the real model (needs a key; costs money)

```bash
cp .env.example .env                       # then put your key in .env (it is git-ignored)
python -m uvicorn app.main:app --port 8000        # terminal 1: the API
python -m streamlit run ui/review.py              # terminal 2: the reviewer UI
```

> This path has **not been run with the current implementation**: no API calls were made while preparing it. Or use `docker compose up` (UI on :8501, API on :8000); the image runs as a non-root user and ships the embedding model. The build and the health and list endpoints were verified (see [verification](docs/verification.md)); processing a real claim in Docker was not, as it needs a real key.

**The same demo in Docker** (no key, non-root, each browser session sees only its own claims, input and resource limits on, a visible scripted-model banner):

```bash
docker compose -f docker-compose.demo.yml up --build      # then open http://localhost:8501
```

### Screenshots (scripted model)

> **These screenshots show the scripted-model demo: the answers are canned, not from a real AI model.** See [docs/media/README.md](docs/media/README.md) for what each shows and how they were made.

| | |
|---|---|
| ![First load: scripted-model banner and empty queue](docs/media/scripted-demo-1-first-load.png) | ![A processed claim awaiting human review](docs/media/scripted-demo-2-covered-awaiting-review.png) |
| *First load: banner, keyword hint, empty queue* | *Claim awaiting review: canned recommendation, evidence and facts* |
| ![Closed after a human override](docs/media/scripted-demo-3-closed-after-override.png) | ![A second browser sees an empty queue](docs/media/scripted-demo-4-second-browser-isolated.png) |
| *Human override recorded next to the AI recommendation* | *A second browser session cannot see the first one's claim* |

### API at a glance

```
POST /claims {"text": "..."}              process a claim; 200 + awaiting_review, or 503/500 + status "failed" (an explicit failure, never a decision)
POST /claims/{id}/retry                   resume a failed or interrupted claim at the step that failed (bounded, default 3)
GET  /claims?status=awaiting_review       the reviewer queue (statuses: awaiting_review, closed, failed, interrupted, processing)
GET  /claims/{id}                         fields, assessment, audit trail
POST /claims/{id}/decision                {"action": "accept|override|refer", "reviewer": "...", "outcome": "covered|partial|not_covered" (override only), "justification": "..."}
```

Other commands:
- Retrieval only (free, local): `python -m eval.retrieval_eval`
- Full evaluation (real model, costs money): `python -m eval.run_all --tag my_run`. It cost about $0.50 for the original MVP; the cost for the current implementation has **not been measured**.

## Status at a glance

| | What it covers |
|---|---|
| **Implemented** | extraction, deterministic rules that return verified facts, retrieval, an assessor with deterministic checks and a question filter, a human-review step (accept, override, refer), error handling with bounded retries, an audit trail, a reviewer UI |
| **Offline-tested** | 445 offline tests with no API key and no network, and an integrated smoke test (`tests/smoke/`, 36 checks) that drives the real Streamlit script against the real API with a **scripted fake model**. It uses Streamlit's test harness, **not a real browser** |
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

## Results of the original MVP (not this implementation)

> **These numbers belong to the original MVP (commit `4a393ff`, Step 7). They were not produced by the current code, which has not been evaluated.** A repeat run of the same assessment logic (commit `db8f99a`) later gave 40 of 40; the single misses move between runs (see [docs/evaluation-status.md](docs/evaluation-status.md)).

Synthetic, labelled data: 5 policies, 40 claims (clean cases plus 10 hard ones with typos, OCR noise, boundaries and ambiguity). Full report: [docs/eval-report.md](docs/eval-report.md).

| Metric | Result | Target |
|---|---|---|
| Field extraction accuracy | 100% | ≥ 90% |
| Decision accuracy | 97.5% (39/40) | ≥ 80% |
| Decisions with a policy citation | 100% | 100% |
| Latency (avg / p95) | 5.2 s / 7.2 s | < 30 s |
| Cost per claim | $0.012 | < $0.10 |

Retrieval alone: top-5 similarity gave 78% recall; adding "always attach exclusions and conditions" gave 99% in the original MVP's full run. A fresh local rerun of the retrieval script gives 96% (different measure, not reconciled; see [verification](docs/verification.md#1-retrieval-evaluation-local-free)).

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
tests/        297 offline tests; tests/smoke/ = offline demo with a scripted model
.env.example  placeholders only; copy to .env (git-ignored)
data/         policies, policy register, 40 labelled claims, data/eval/ (29 uncertainty claims, label corrections)
eval/         run_all, retrieval_eval, uncertainty_eval, adjusted_metrics, citation_metrics; eval/results/ + MANIFEST.md
docs/         PRD, architecture, review, eval report, evaluation-status, decisions, learning-roadmap, manual-review
```

## Limitations (honest)

- **Synthetic data, one author.** Scores show the pipeline works, not how it behaves on real claims. One eval run; LLM output can vary.
- **Known weakness: doubt about an exclusion.** For claim 33 (cost-shared lift, possible "hire or reward") the original MVP answered `covered` in one run and `needs_info` in another. The current code **cannot detect this deterministically**: the checks that would (a verdict for every exclusion) depend on the deferred verdict format. It is left to the model and the human reviewer.
- **Extraction gaps.** The extractor can drop who did what: in claim_30 "I crashed ... I had several drinks" became a passive summary, so the assessor asked who was driving. The policy register has no registration country, so clause E-3.7 ("outside the country of registration") cannot be checked from our data (claim_35). Neither is addressed.
- **The filter relies on the model's labels.** A question the model labels as being about a verified fact is removed, even if it was really about something else. It is never lost: removed questions stay on the assessment and are shown to the handler. Only the accepted answer's removals are kept (a rejected answer's are only counted in the log).
- **The UI was checked in a real browser only with the scripted model.** Real Chrome (via `tests/smoke/browser_check.py`, 15 checks) and Streamlit's headless harness both pass, but only against canned answers; layout was reviewed on one screen size, and the prompts were never run against the real model.
- **Not evaluated.** The current implementation has no evaluation results. Earlier experimental results exist, with their provenance, but they are not results of this code.
- **Design consideration: duplicated rule facts.** The rule facts are stored twice in a claim's saved state (once on the rules result and once on the assessment). It is harmless and keeps each record self-contained, but it enlarges the stored state. Left as is for now.
- **The question filter proves redundancy, not necessity.** It removes only questions about facts the rules verified. Whether any other question is *necessary* cannot be checked in code; such questions are kept and labelled.
- **Facts describe checks, not truth.** The incident date, for example, is stated by the claimant; "verified" means it was checked against the policy period.
- **Evaluation data has known defects.** A generator bug put the report date before the incident date in three evaluation claims, and one label (`h11`) is disputed. The files are preserved unchanged and documented in `data/eval/label_corrections.json`.
- **Retrieval at this scale is easy:** the assessor sees about 13 clauses, near the whole policy. Real 50-page policies need query rewriting and reranking.
- **Text input only.** No PDF/OCR ingestion. No authentication or multi-tenancy (out of scope by design).
- **Prompt-injection defence is layered but not proven:** schema-constrained output, the assessor never sees raw claim text, and a regex scan. It handled the injected test claim; a determined attacker is untested.
- **Docker was verified without a real key.** Build, start, health and list endpoints, the scripted-model demo (all six scenarios, restart persistence, non-root, no network needed for the embedding model) all pass. Processing a claim with a real key in a container, load behaviour and a cloud deployment were not tried.
- Claim listing reads the checkpoint store; a real system would keep a claims table.
- **Referred claims cannot be reopened yet.** `refer` closes the claim with outcome `referred`; there is no endpoint to attach new information and re-run the assessment. Reopening is planned with the claims table.
- **Locking is single-process.** The per-claim lock that prevents double finalisation lives in the API process. With several workers a database-level unique constraint is required.
- **Retries are manual.** There is no background queue or automatic re-processing; a person or caller triggers `/retry`. There is no circuit breaker.
- **No manual-handling path for failed claims.** If the AI step cannot be recovered, the handler cannot finalise the claim without an AI recommendation (the extracted fields are shown, but the claim is not decidable).
- **Concurrency control is single-process.** The per-claim locks (finalisation and retry) and the set of "claims being processed" live in the API process. With several workers a database-level constraint is required.
- **Interrupted-claim detection is single-process.** A claim is "interrupted" if it is part-way through and this process is not running it. In a multi-worker deployment, a claim running in another worker would look interrupted and could be retried twice.
- **No input size limit by default.** Limits on claim length, request size and claim counts exist but are off unless configured (the public-demo compose file turns them on); rate limiting is left to the platform or a proxy.
- **Duplicate LLM calls are possible.** The workflow checkpoints after a step completes. If the process dies, or the checkpoint write fails, after the LLM replied but before the checkpoint was saved, that step runs again on retry and is billed twice. Worst case per claim: each LLM step makes at most 2 content attempts x 3 HTTP attempts (1 + `LLM_MAX_RETRIES`), and a claim can be retried `MAX_CLAIM_RETRIES` times, so at most 12 + 3 x 6 = 30 requests across its life (failed HTTP requests are mostly not billed).
- **Simulated versus real failures.** Failure handling is verified at three levels: (1) fake exceptions in unit tests; (2) the real Anthropic SDK against a local stub server that returns 500/529/429/401/400 (the exact number of HTTP attempts is asserted); (3) the real Anthropic API, only for a 401 (invalid key) and an unreachable endpoint. A real 429, 5xx or timeout from Anthropic was never observed, only simulated.
- **Reviewer identity is unauthenticated.** `reviewer` is a free-text name or ID supplied by the client, so it is recorded but not verified. Authentication and roles are future work.

## Next

Evaluate the current implementation when budget allows (see [docs/evaluation-status.md](docs/evaluation-status.md)), then consider: the verdict format and a compact version of it, a corrected evaluation dataset, a registration country in the policy register, PDF ingestion, a claims table, and auth/roles.

Docs: [PRD](docs/prd.md) · [Architecture](docs/architecture.md) · [Design review](docs/review.md) · [Eval report (original MVP)](docs/eval-report.md) · [Evaluation status](docs/evaluation-status.md) · [Decisions](docs/decisions-d1-d7.md) · [Verification evidence](docs/verification.md) · [Evaluation runbook](docs/evaluation-runbook.md) · [Fly.io deployment](docs/deployment-fly.md) · [Security and scalability](docs/security-and-scalability.md) · [Learning roadmap](docs/learning-roadmap.md) · [Manual review](docs/manual-review-claims.md)
