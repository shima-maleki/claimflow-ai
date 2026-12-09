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
