# ClaimFlow AI: Architecture (v2)

## Overview
A FastAPI service runs a LangGraph workflow. Each node is one agent step. The graph pauses before the final node so a human can review.

```mermaid
flowchart LR
    U[Claim upload] --> API[FastAPI]
    API --> E[Extract] --> V[Validate + rules]
    V -->|a rule settles it: missing data, mismatch, late, expired| N[Needs info / not covered]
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

The final record stores outcome, action, reviewer, justification, a server-side UTC timestamp, the AI decision, its source (rules, llm or fallback), the model's self-reported confidence (kept for analysis only, not calibrated), and an `overridden` flag. The AI assessment, the raw human input and the earlier audit entries are never modified (tested for all three actions).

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

## Verified facts, questions and citation checks (simplified implementation)

> **Status: implemented and unit-tested offline; NOT evaluated.** No evaluation has been run on this implementation. Nothing here claims an improvement in decision accuracy, citation faithfulness, latency or cost. See `eval/results/MANIFEST.md` for which implementation produced each saved result.

### What problem it addresses
An offline measurement on saved results of an earlier, experimental design found that 42 of 53 AI-made `needs_info` assessments (79%, over 21 distinct claims counted across repeated runs) asked the claimant to confirm the policy period, which the deterministic rules had already checked. The cause was a design gap: the rules reported only problems, so "no issues" could not be told apart from "not checked", and the assessor never saw the policy dates. Those questions changed no decision; they wasted a handler's time.

### Verified facts
The rules (`app/agents/validate.py::validate_claim`) now return **facts**. Each fact has a status, a source and a validation method, written into the data itself.

| Status | Meaning |
|---|---|
| **verified** | the rule ran on the inputs present and has a result (`holds` says whether the check passed). It means *checked*, not *true in the world*. |
| **missing** | a required input is absent from the claim |
| **contradictory** | two inputs conflict (for example claim versus register, or report date before incident date) |
| **unknown** | the rule could not run (an input is absent, or the inputs are inconsistent) |

| Fact | Source of the values | Validation method | Clause it settles | What "verified" does *not* prove |
|---|---|---|---|---|
| `required_fields_present` | claim fields (LLM extraction, validated by Pydantic) | every `REQUIRED_FIELDS` entry is present | none | that the values are right |
| `policy_found` | claimed policy number against `data/policy_register.json` | exact lookup | none | that the claimant owns the policy |
| `vehicle_matches_policy` | claimed registration against the register | equal after removing spaces and upper-casing | none | that this vehicle was involved |
| `policy_in_force` | claimant-stated incident date against register start and end | `start <= date <= end` | the policy-period clause | that the stated date is the real date |
| `reported_in_time` | claimant-stated incident and report dates | `0 <= delay <= 30 days` | the reporting clause | that the report date is genuine |
| `dates_consistent` | the same two dates | the report date is not before the incident date | none | which of the two dates is right |

A report date before the incident date is recorded as a **contradictory** fact and shown to the human, but it never forces a decision (decision D2): the policy wording does not require one.

### What the assessor receives and returns
- It receives the facts as a `<verified_facts>` block (status, result, detail, clause ids) and every policy clause tagged with its section.
- Its output keeps the original assessment structure and adds `missing_information` (structured questions) and `contradictions` (quoted statements that cannot both be true).
- Each question has a **kind**: `fact` (about a missing, unknown or contradictory fact), `exclusion`, `contradiction`, `amount`, or `other`. A clause link or a fact key **explains** why a question is asked. It does **not** prove the question is necessary.

### The question filter: only provably redundant questions are removed
| Situation | Treatment |
|---|---|
| a `fact` question about a verified fact that holds | removed |
| an `amount` or `other` question linked to a clause a verified fact has settled | removed |
| questions about missing, unknown or contradictory facts; about an exclusion; about a contradiction; about the payable amount | kept |
| a question with no link ("weak link") | **kept**, labelled for the handler |
| a link to a clause or fact that does not exist | technical failure (fabricated reference) |
| **any contradiction in the claim** (a contradictory rule fact, or one the model reported) | **nothing is removed**: a "verified" fact was checked against claimant-stated values, and a contradiction may mean one of them is wrong |

Nothing is removed because it merely looks unimportant. Removed questions are stored on the assessment (`suppressed_questions`) and shown to the handler, so nothing is silently hidden; the log records only a count.

### Deterministic checks (`app/agents/verify.py`)
> **These checks are structural. They verify that a citation exists, belongs to this policy, and is the right *kind* of clause for the decision. They do NOT verify that the cited text actually supports the conclusion. That semantic citation faithfulness is not measured, not claimed, and has never been evaluated for this implementation.**

Presence and validity of citations (a decision other than `needs_info` cites a clause that exists) are rejected as **technical** failures, as before. These **semantic** checks lead to one re-ask, and then to a fallback `needs_info` flagged `unsupported_conclusion`:

| Check | Meaning |
|---|---|
| `citation_role_mismatch` | covered or partial must cite a "What is covered" clause (partial: at least two clauses) |
| `unsupported_not_covered` | not_covered must cite an exclusion or a "Not covered under this policy" clause |
| `missing_info_required` | needs_info must carry a question or a contradiction |
| `decision_inconsistent` | open questions cannot come with a definitive decision |
| `question_link_mismatch` | each question kind carries the link it needs |

### Three kinds of "not a clean answer"
| Outcome | Recorded as | Example |
|---|---|---|
| technical failure | claim `status: failed`, no assessment | API outage, malformed output, a made-up clause id |
| uncertainty | decision `needs_info` with questions; `basis` `insufficient_information` or `contradictory_information` | the claim does not say whether the car was locked |
| exclusion | decision `not_covered` (or `partial`) citing the exclusion; `basis` `exclusion_applies` | the claim states an excluded use |
| unverifiable AI answer | `needs_info`, `source: fallback`, flag `unsupported_conclusion` | the model keeps citing the wrong kind of clause |

### Four different things that go wrong, kept apart
| | Unnecessary question | Unnecessary referral | Unsupported coverage decision | Incorrect coverage decision |
|---|---|---|---|---|
| What it is | an extra question; the decision is still right | `needs_info` where the decisive facts were already in the claim | a definitive decision while a deciding fact was unknown | a definitive decision that differs from the right answer |
| Addressed here | **yes, for the provably redundant kind** | no | no, see below | no |

### What was deferred, and the dependency
The per-exclusion verdict format (a verdict `not_triggered`, `triggered` or `undetermined` for every exclusion clause) is **deferred**. Four checks depend on it and are therefore **not implemented**: that every exclusion was considered; that a triggered exclusion quotes the claim; that doubt about an exclusion cannot end as `covered`; that every exclusion in doubt is cited. As a result, **a confident `covered` that hides an arguable exclusion cannot be caught deterministically in this version.** It is left to the model's judgement and to the human reviewer. Also deferred: a compact verdict format, any additional LLM-based verification, and the second LLM sample (removed: decision D6).

### Confidence
`Assessment.confidence` is the model's self-report. It is optional, **not calibrated, and never used** to accept, reject or route an answer (a test asserts that no decision code reads it). `Assessment.source` records who produced an assessment: `rules`, `llm` or `fallback`; `None` means it was saved before the field existed.

### How this was verified (and what was not)
| Verified | How |
|---|---|
| Behaviour of every rule, fact, filter case and check | 297 offline unit tests (no key, no network), including negative tests: made-up clause or fact ids, a clause from another policy, a wrong clause role, an API failure inside the assessor, a verification failure followed by prose, questions that must not be removed, questions that must be removed, and a contradiction next to a "verified" fact |
| That each safeguard really is protected by a test | deliberate breakage of the code (15 distinct mutations across the build and the review): each was caught by a test |
| The UI against the real API | `tests/smoke/`: the real Streamlit script, real HTTP, the real workflow, checkpoints, assessor and checks, with a **scripted fake model** (31 checks) |
| Claim-derived text cannot become active Markdown in the UI | a unit test with an image, a link, HTML and math in the claim. This is a **rendering safeguard only**; it is not complete prompt-injection protection |

| **Not** verified | Why |
|---|---|
| Behaviour in a real browser (layout, styling, mouse interaction) | no browser automation is installed, and a headless Chrome capture showed only Streamlit's loading placeholder |
| The prompts and the real model's behaviour | no API calls were made; the fake model returns canned answers |
| Accuracy, citation faithfulness, latency, cost | the implementation has not been evaluated |
| Processing a claim inside Docker, restart persistence, a real key | no key or paid calls; the build, health and list endpoints were checked ([verification](verification.md)) |

### Known limitations of the implemented system
- **Hidden exclusions:** a confident `covered` that hides an arguable exclusion cannot be caught deterministically (the verdict format is deferred).
- **Extraction gaps:** who did what can be lost in the summary (claim_30); the register has no registration country (claim_35).
- **Dataset defects:** the report date precedes the incident date in three evaluation claims (a generator bug), one label (`h11`) is disputed, and three labels are weak. The files are preserved unchanged.
- **Single-process control:** the per-claim locks and the detection of interrupted claims work in one process only.
- **No authentication:** `reviewer` is free text, not an identity.
- **No input-size limit:** a submission may be arbitrarily long.
- **Docker verified only partly:** the build and the health and list endpoints work; processing a claim in a container was not tried. The container runs as root.
- **No manual-handling path** for failed claims; retries are manual; referred claims cannot be reopened.
- **Design consideration, duplicated rule facts:** the rule facts appear twice in a claim's saved state (on the rules result and on the assessment). It keeps each record self-contained at the cost of a larger stored state. Left as is deliberately.
- **Prompt injection is not solved.** Layers exist (schema-constrained output, the assessor never sees the raw claim text, a regex scan, plain-text rendering in the UI), but none is claimed to be complete.
