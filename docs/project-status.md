# ClaimFlow AI: project status

> Written so that you can explain, debug and rebuild each part yourself. For the file-by-file study plan see [learning-roadmap.md](learning-roadmap.md).

## Where the code lives

| Layer | Where | State |
|---|---|---|
| Original MVP | `main` / commit `4a393ff` | pushed |
| Human-in-the-loop | commit `fda49c9` | pushed on `improve/hitl-and-error-handling` |
| Error handling | commit `db8f99a` | pushed on `improve/hitl-and-error-handling` |
| CI fix for offline tests | commit `e21fe3b` | pushed, CI passes |
| **Verified facts, structured questions, deterministic checks** | branch `simplified/verified-facts` (a separate folder, `~/clainflow_ai_simplified`) | **uncommitted, awaiting your review** |
| The earlier experimental implementation | `~/clainflow_ai_experimental_backup/` | preserved, not adopted |

## Completed features

**Original MVP.** Synthetic policies, a register and 40 labelled claims; Pydantic schemas; extraction with a tool call; deterministic rules; one-chunk-per-clause retrieval in Chroma that always attaches every exclusion and condition; an assessor with a clause-citation guardrail; a LangGraph workflow with a human pause and a SQLite checkpoint; FastAPI endpoints; a Streamlit reviewer screen; Docker files; CI.

**Human-in-the-loop (approved).** Accept, override or refer; an override needs an explicit different outcome and a justification; the AI recommendation, reviewer and timestamp are preserved; one finalisation per claim.

**Error handling (approved).** Classified failures; explicit `failed` and `interrupted` statuses; the SDK owns API retries; bounded manual retries that resume at the failed step; JSON logs without claim text; an explicit request timeout.

**Simplified implementation (this branch, unit-tested, not evaluated).**
- Facts with a source and a method for every rule (`required_fields_present`, `policy_found`, `vehicle_matches_policy`, `policy_in_force`, `reported_in_time`, `dates_consistent`), in four statuses.
- A contradictory date is recorded and shown, never forced into a decision.
- Rule-generated questions tied to a fact; structured questions from the assessor with a kind and a link.
- A filter that removes only provably redundant questions, keeps them visible, and logs only a count.
- Deterministic citation role checks, and a requirement that `needs_info` says what is needed.
- `Assessment.source` and an optional, uncalibrated confidence; the 0.7 warning is gone; old saved records still load.
- Evaluation assets with provenance: datasets, label corrections, scripts, valid results and a checksummed manifest.

## Remaining issues

**Quality**
1. **A hidden exclusion cannot be caught deterministically.** A confident `covered` while an exclusion is arguable (the claim 33 pattern) needs the deferred verdict format to detect. The original MVP answered claim 33 differently in different runs.
2. The question filter proves redundancy, not necessity; other questions are kept and labelled, and document requests may be unnecessary.
3. The extractor can drop who did what (claim_30), and the policy register has no registration country (claim_35). Neither is addressed.
4. A contradiction is only reported by the model if it notices one; the rules record only the date contradiction.
5. The prompt changes are untested against the real model, and the UI is untested in a real browser (a headless Chrome attempt showed only a loading placeholder).
6. The filter relies on the model's question labels; a mislabelled question is removed but stays visible to the handler.
   - **Design consideration:** the rule facts are stored twice in saved state (rules result and assessment). Documented, not changed.

**Evaluation**
7. The simplified implementation has not been evaluated (API usage limit; see [evaluation-status.md](evaluation-status.md)).
8. The data is synthetic and small. Three labels are weak (`claim_03`, `claim_30`, `claim_35`), one is disputed (`h11`), and a generator bug put the report date before the incident date in three claims.
9. No LLM-judged measure of citation faithfulness exists, and the deterministic citation checks are structural only.

**Production readiness**
10. Locks and interrupted-claim detection work in one process only; no authentication; `reviewer` is free text; no input size limit; referred claims cannot be reopened; failed claims have no manual-handling path; retries are manual; no PDF or OCR; Docker was built and its health and list endpoints checked, but no claim was processed in a container; claim listing reads the checkpoint store.

## Proposed improvements (nothing is started)

| Priority | Item | Why | API cost |
|---|---|---|---|
| P0 | Review the three weak labels yourself with [manual-review-claims.md](manual-review-claims.md) | a consistent answer key | none |
| P0 | Master the code with [learning-roadmap.md](learning-roadmap.md) | your stated goal | none |
| P1 | Evaluate the simplified implementation (see evaluation-status) | the missing evidence | a few dollars |
| P1 | A registration country in the register and a deterministic rule for clause E-3.7 | claim_35 | none for the rule |
| P1 | Keep who did what in the extractor output | claim_30 | needs an evaluation |
| P2 | A corrected evaluation dataset (decision D7, option C) | removes the known defects | a re-run |
| P2 | The verdict format, then a compact version, evaluated against each other | the deferred checks | an evaluation |
| P3 | A claims table; authentication; input limits; full Docker verification; PDF | production readiness | none |
