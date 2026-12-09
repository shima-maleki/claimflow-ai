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
