# ClaimFlow AI: Architecture (v2)

## Overview
A FastAPI service runs a LangGraph workflow. Each node is one agent step. The graph pauses before the final node so a human can review.

```mermaid
flowchart LR
    U[Claim upload] --> API[FastAPI]
    API --> E[Extract] --> V[Validate + rules]
    V -->|invalid / low confidence| N[Needs info]
    V --> R[Policy RAG] --> A[Assess]
    A --> H[/Human review/]
    N --> H
    H --> D[(DB + audit log)]
    P[(Policy docs)] --> R
```

## Components
| Component | Tech | Role |
|---|---|---|
| API | FastAPI | Upload, fetch state, submit human decision |
| Orchestrator | LangGraph | Runs steps, holds shared state, pauses for human |
| LLM | Claude API | Extraction and coverage reasoning |
| Vector store | Chroma | Policy clause retrieval |
| Storage | SQLite (Postgres later) | Claims, decisions, audit log, LangGraph checkpoints |
| UI | Streamlit | Reviewer screen |

## Design decisions
- **Structured output (Pydantic)** so LLM output is validated, not free text.
- **RAG with citations** so every decision is explainable.
- **Interrupt before human review** so AI never finalises.
- **Audit log per step** for traceability.

- **Deterministic rules before the LLM** (policy active, amount within limit); the LLM handles judgement only.
- **Failure handling:** retry on invalid JSON, then route to human.
- **Persistent checkpointer** so paused reviews survive restarts.
- **Clause-level chunking** with clause ID metadata for precise citations.
- **Prompt-injection defence:** claim text is data only; output is schema-constrained.
- **Observability:** latency, tokens, and cost logged per step.

## Evaluation
Labelled synthetic claims in `eval/`; script reports extraction accuracy, retrieval hit-rate, and decision agreement.

## As built (differences from the design above)
- **Retrieval v2:** top-3 coverage clauses by similarity plus *all* exclusions and conditions of the matched product (recall 78% to 99%). Query rewriting was left out: exclusions are always present, so it could only help coverage retrieval, which already scored well.
- **Assessor input:** extracted fields only, never the raw claim text (second prompt-injection layer).
- **Rule-settled claims** skip retrieval and the LLM and go straight to human review with cited clauses.
- **State:** SQLite checkpointer (LangGraph); audit entries per step hold name, time, duration and summary. Token and cost metering lives in the eval harness, not the API.
- **Not built:** PDF/OCR ingestion, auth, a claims table, Postgres.

## Human review contract (as built)
The graph pauses before `human_review`; only this node can set `final`, and it refuses to run without a human decision or on an already-finalised claim.

| Action | Meaning | Requires | Outcome |
|---|---|---|---|
| `accept` | Agree with the AI recommendation | `reviewer` | the AI decision (`needs_info` becomes `referred`) |
| `override` | Disagree; choose a different decision | `reviewer`, explicit `outcome` (covered / partial / not_covered) different from the AI's, justification | the chosen outcome |
| `refer` | Return for further investigation | `reviewer`, justification saying what is needed | `referred` |

The final record stores outcome, action, reviewer, justification, a server-side UTC timestamp, the AI decision and confidence, and an `overridden` flag. The AI assessment, the raw human input and the earlier audit entries are never modified (tested for all three actions).

**Known limitations**
- Referred claims are closed with outcome `referred`. Reopening with new information and re-running the assessment is not implemented.
- The per-claim lock that prevents double finalisation is process-local. Multiple workers need a database-level constraint (see the claims table in the improvement plan).
- `reviewer` is client-supplied and not authenticated.

## Error handling (as built)
Principle: **fail closed**. A technical failure is recorded as a `failure` on the claim and is never converted into a Decision, Assessment or `needs_info`.

```mermaid
flowchart LR
    N[Node runs] -->|ok| NEXT[Next node / pause for human]
    N -->|exception| C{classify}
    C --> S[StepFailure: step, kind, retryable]
    S --> R[API records failure + audit entry<br/>status = failed]
    R -->|POST /retry, max 3| RES[resume at the failed step<br/>earlier steps not repeated]
```

- **Layering.** The Anthropic SDK owns transient-API retries (exponential backoff + jitter, `Retry-After`). `call_tool` owns bounded retries for invalid output. `retry_call` (backoff + full jitter) owns local I/O (retrieval). Nothing is retried at two layers.
- **Classification** (`app/core/errors.py`): `llm_timeout`, `llm_network`, `llm_rate_limited`, `llm_unavailable` (retryable); `llm_auth`, `llm_request_rejected`, `internal_error` (not retryable); `invalid_output`, `retrieval_failed`, `storage_error`, `interrupted` (retryable). Users see a fixed safe message per kind; raw exception text stays in the logs.
- **State.** `failure` and `retries` live in the LangGraph state next to the audit trail. A failed step adds an audit entry (`FAILED <kind>`); a retry appends the new attempt, so the history shows both.
- **Statuses.** `failed`, `interrupted` (half-done with nothing running it), `processing`, `awaiting_review`, `closed`. Only `awaiting_review` accepts a human decision.
- **Logging** (`app/core/log.py`): JSON lines keyed by claim id; metadata only, no claim content.
- **A deterministic rule result is not a decision.** A failed claim may still show `rules` (for example an expired-policy finding) because those are computed without the LLM; it has no `assessment`, and cannot be finalised.

### Guarantees and how they are tested
| Guarantee | Mechanism | Test |
|---|---|---|
| No loop exceeds its limit | SDK `max_retries`, `call_tool` 2 attempts, `retry_call` 3 attempts, `MAX_CLAIM_RETRIES`, all counted | real SDK vs local stub counts HTTP attempts; manual retries capped even with 12 concurrent requests; total LLM calls for a claim = 2 x (1 + 3) |
| Failure is never a decision | failure stored apart from `assessment`/`final`; only `awaiting_review` accepts a decision | 8 error classes x 2 steps + retrieval + invalid output: no decision word in any response, no `assessment`/`final`, decisions return 409 |
| Audit is preserved | append-only `audit` channel; failures add `FAILED <kind>` entries | prefix equality across failure, failed retry, successful retry, restart, final decision |
| No secrets/claim text leaked | fixed user messages; logs hold ids, step, kind, error class, counts only; rejection reasons are fixed codes | worst-case exception messages containing an API key and claim text; DEBUG logging of every library |
| Concurrent retries run once | per-claim lock with the status re-checked inside it; `_active` set marks running claims | 10 simultaneous retries: one 200, nine 409, one extra LLM call |

### Limitations of the failure handling
- Retries are manual; no queue, background retry or circuit breaker.
- No manual-handling path: an unrecoverable AI failure leaves the claim undecidable.
- Locks and the `_active` set are process-local. Concurrency control and interrupted-claim detection are not valid across several workers (a claim running in another worker looks interrupted). Fixing this needs a claims table with a database-level constraint (planned).
- No input size limit on submissions.
- Duplicate LLM calls are possible when a failure happens after the model replied but before the step's checkpoint was written; the step then re-runs on retry. Worst case 30 LLM requests per claim across retries.
- Failure paths were verified with fakes, with the real SDK against a local stub, and with the real API only for a 401 and an unreachable endpoint. Real Anthropic 429/5xx/timeouts were not observed.
