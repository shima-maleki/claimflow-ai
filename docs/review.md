# Review of PRD and Architecture v1

## Technical architect review
| # | Issue | Fix applied |
|---|---|---|
| 1 | The graph is purely linear. There is no handling for failed extraction or low confidence. | Added a conditional route: invalid or low-confidence claims go to `needs_info` and skip RAG and assessment. |
| 2 | No failure strategy for LLM calls (bad JSON, timeouts). | Added retry with schema validation, then fall back to human review. |
| 3 | Decision logic is entirely LLM-based. Hard rules (policy expired, amount above limit) should be deterministic. | Added a deterministic rules step before the LLM assessment. |
| 4 | LangGraph's in-memory checkpointer loses paused claims on restart. | Use the SQLite checkpointer so reviews survive restarts. |
| 5 | Policy chunking is unspecified, and it is the main quality driver in RAG. | Chunk by clause or section and store the clause ID as metadata. |
| 6 | Prompt injection: claim text could say "approve this claim". | Treat claim text as data, never as instructions, and use schema-constrained output. |
| 7 | No observability. | Log per-step latency, tokens, and cost in the audit log. |

## Product manager review
| # | Issue | Fix applied |
|---|---|---|
| 1 | Success metrics lack a baseline and a labelled test set definition. | Defined the eval set: 30 claims, with 10 covered, 10 not covered, 5 partial, and 5 edge or fraud cases. |
| 2 | The handler's workflow is vague. | Added the user journey and the review-screen content. |
| 3 | Overconfidence is a business risk (wrongly approving a claim). | Added a rule: the AI only recommends, and low confidence is flagged prominently. |
| 4 | "Risk flags" is undefined. | Defined 4 concrete flags: late reporting, amount above typical, missing documents, inconsistent details. |
| 5 | No build order, so scope could creep. | Added a milestone order that matches the build steps. |
