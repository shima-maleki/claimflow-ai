# ClaimFlow AI learning roadmap

Based on the **committed simplified implementation** on branch [`simplified/verified-facts`](https://github.com/shima-maleki/claimflow-ai/tree/simplified/verified-facts), built on the approved commit `e21fe3b`. The approved code is also on GitHub: [`improve/hitl-and-error-handling`](https://github.com/shima-maleki/claimflow-ai/tree/improve/hitl-and-error-handling). Topics 9, 6, 3, 14 and 15 contain the files that differ from that branch.

## How to use this roadmap
- Work **in order**; each topic builds on earlier ones. Budget 1 to 3 hours per topic.
- **No API spending is needed.** Every exercise uses fakes, saved results or local code. Where something would call the API, skip it.
- Per topic: (1) read the files, (2) run the named tests, (3) do one exercise, (4) answer the interview questions aloud without notes.
- Test command from the repository root, with no key set: `env -u ANTHROPIC_API_KEY python -m pytest <file> -q`.
- **Rebuild test.** After a topic, close the file and re-write its main function from memory; the named tests tell you when you are right.

---

## 1. Business requirements and architecture
- **Files:** `docs/prd.md`, `docs/architecture.md`, `docs/review.md`, `docs/decisions-d1-d7.md`, `docs/evaluation-status.md`, `README.md` (the mermaid diagram).
- **Functions:** none.
- **Depends on:** nothing.
- **Exercises**
  1. Redraw the README flow from memory, marking which steps call an LLM.
  2. For each PRD success metric, name the file or command that measures it, and say which have **no current evidence** for the simplified code.
  3. Read decisions D1 to D7 and write one sentence of justification for each in your own words.
- **Interview questions**
  - Why do deterministic rules run before the LLM, and why must a human make the final decision?
  - What is deliberately deferred (the verdict format, a second sample, LLM-based verification), and what does that cost you?
  - Why does this repository refuse to claim an improvement it has not measured?

## 2. Project structure
- **Files:** `app/schemas/`, `app/core/`, `app/agents/`, `app/rag/`, `app/main.py`, `app/pipeline.py`, `ui/review.py`, `eval/`, `data/`, `tests/`, `docs/`.
- **Functions:** `app/pipeline.py: run_pipeline` (a sequential version of the workflow used by evaluation scripts).
- **Depends on:** topic 1.
- **Exercises**
  1. `grep -rn "^from app\|^import app" app | sort`: draw the import graph and check the layering (schemas, core, agents and rag, main).
  2. Explain why `pipeline.py` and `graph.py` both exist.
- **Interview questions**
  - How would a new engineer find where a claim's decision is made?
  - Why are schemas in their own module?

## 3. Pydantic schemas
- **Files:** `app/schemas/claim.py`; tests `tests/test_data.py`, `tests/test_assess_facts.py` (legacy-record tests), `tests/test_human_review.py`.
- **Classes and functions:** `Decision`, `RiskFlag`, `ExtractedClaim`, `Citation` (now with `section`), `Fact`, `MissingInfo`, `Verification`, `Assessment` (now with `source`, optional `confidence`, `facts`, `missing_information`, `suppressed_questions`, `contradictions`), `AssessmentDraft`, `PolicyRecord`, `LabelledClaim`, `RuleResult` (now with `facts`), `FinalOutcome`, `outcome_of`, `_meaningful`, `HumanDecision`.
- **Depends on:** the `pydantic` v2 library.
- **Exercises**
  1. Print `AssessmentDraft.model_json_schema()` and find where the five question kinds appear.
  2. Add a validator so a `Fact` with status `verified` must have `holds` set, and write a test (offline).
  3. Read `test_assessments_saved_before_these_fields_existed_still_load` and explain what keeps old saved data readable.
- **Interview questions**
  - Why is `confidence` optional and `source` allowed to be `None`?
  - How do you add a field without breaking stored data?
  - `Literal` versus `Enum`: when would you use each?

## 4. Claude API and tool calling
- **Files:** `app/core/llm.py`, `app/core/config.py`, `app/core/errors.py` (`PipelineError.code`), `app/agents/extract.py` (`SYSTEM`, `TOOL`), `app/agents/assess.py` (`SYSTEM`, `TOOL`); tests `tests/test_extract.py`, `tests/test_failures.py`.
- **Functions:** `get_client`, `call_tool`, `OutputRejected` (with `code` and `issues`), `_safe_reason`; `Settings`.
- **Depends on:** the `anthropic` SDK, `pydantic-settings`, topic 3.
- **Exercises**
  1. Draw `call_tool`'s loop: call, find the tool block, parse, retry with the error, give up.
  2. List the reason codes a rejected answer can carry (`unknown_citation`, `unknown_fact`, `missing_citation`, `validation_error`, `verification_failed`, `no_tool_call`) and say which are technical and which are semantic.
  3. Write a fake client that answers in prose twice and predict the exception.
- **Interview questions**
  - What is a tool call and why is it better than asking for JSON in text?
  - Which retries belong to the SDK and which to `call_tool`, and why never both?
  - Why does the log record a reason code and never the rejected text?

## 5. Claim extraction
- **Files:** `app/agents/extract.py`; `tests/test_extract.py`; sample inputs `data/claims/claim_26.json` (missing facts), `claim_30.json` (injection), `claim_40.json` (OCR noise).
- **Functions:** `extract_claim`.
- **Depends on:** topics 3 and 4.
- **Exercises**
  1. Mark each rule in the `SYSTEM` prompt with the failure it prevents.
  2. Offline: add an optional `driver` field to `ExtractedClaim` and the prompt; see which tests break.
  3. Compare `claim_30`'s raw text with the saved extraction in `eval/results/regression_old_concurrent.json` and read the extraction problem in `docs/manual-review-claims.md`.
- **Interview questions**
  - How do you stop the model inventing a missing policy number?
  - What is lost when a summary replaces the original text, and who pays for it?

## 6. Deterministic validation (facts)
- **Files:** `app/agents/validate.py`, `data/policy_register.json`; tests `tests/test_validate.py`, `tests/test_facts.py`.
- **Functions and constants:** `load_register`, `norm_reg`, `validate_claim`; `REQUIRED_FIELDS`, `REPORTING_LIMIT_DAYS`, `PERIOD_CLAUSE`, `REPORT_CLAUSE`, `MISSING_FIELD_QUESTIONS`, `SRC_CLAIM`, `SRC_REGISTER`, `SRC_DATES`, `INJECTION_PATTERNS`.
- **Depends on:** topic 3.
- **Exercises**
  1. Read `validate_claim` top to bottom. For each of the six facts, write down its source, its method and its four possible statuses.
  2. Run `pytest tests/test_facts.py -v` and explain one row of the truth table for two products.
  3. Offline: add a seventh fact, `claimed_amount_positive`, with a truth-table test.
- **Interview questions**
  - What does "verified" mean and what does it not mean?
  - Why is a report date before the incident only recorded (decision D2) and never a decision?
  - What is the difference between `missing` and `unknown`?

## 7. Embeddings and ChromaDB
- **Files:** `app/rag/policy_index.py` (`parse_policies`, `build_index`), `data/policies/policy_a.md` to `policy_e.md`; `tests/test_rag.py`.
- **Depends on:** `chromadb` (local ONNX embeddings, no API).
- **Exercises**
  1. Run `pytest tests/test_rag.py -v` and explain why one chunk per clause is used.
  2. In a shell, build an `EphemeralClient` index and query "engine seized on the highway"; print the distances.
  3. Change the chunking to two clauses per chunk and note what breaks.
- **Interview questions**
  - What is an embedding and what does "close" mean?
  - Why store the clause id and the section as metadata?

## 8. Policy retrieval
- **Files:** `app/rag/policy_index.py` (`retrieve`, `clauses_for_claim`, `clause_citations`), `eval/retrieval_eval.py`.
- **Depends on:** topic 7.
- **Exercises**
  1. Run `python -m eval.retrieval_eval` (local, free) and reproduce the recall table.
  2. Explain from the output why similarity alone misses exclusions.
  3. Find where the `section` of each clause is attached, and why the role checks in topic 9 need it.
- **Interview questions**
  - Why filter by policy product first, and why always attach every exclusion?
  - How do you evaluate retrieval separately from the final answer?

## 9. Coverage assessment and deterministic checks
- **Files:** `app/agents/assess.py`, `app/agents/verify.py`, `app/pipeline.py`; tests `tests/test_assess.py`, `tests/test_assess_facts.py`, `tests/test_verify.py`.
- **`assess.py`:** `SYSTEM`, `TOOL`, `render_facts`, `assess_from_rules`, `_fallback`, `assess_claim` (inner `parse`).
- **`verify.py`:** `Issue`, `verified_facts`, `verified_clause_ids`, `citation_role_issues`, `filter_redundant_questions`, `question_issues`, `verify_draft`, `derive_basis`.
- **Depends on:** topics 3, 4, 6, 8.
- **Exercises**
  1. Read `parse` inside `assess_claim`. List, in order, what is rejected as a **technical** failure, what is filtered, and what is checked **semantically**.
  2. Read `test_a_question_about_a_verified_fact_never_reaches_the_handler` and trace which functions run.
  3. Mutation exercise: make `filter_redundant_questions` drop nothing, run the tests, and see which fail; then make it drop too much and see which fail. Restore it.
  4. Write the decision table: which decision requires which kind of clause?
- **Interview questions**
  - Why does the assessor never see the raw claim text?
  - Why does the filter remove only *provably redundant* questions, why is a clause link not proof that a question is necessary, and why does the filter switch itself off when a contradiction exists?
  - Why do the deterministic citation checks not prove that a clause supports the conclusion?
  - What can this version **not** catch (a hidden exclusion), and why, given the deferred verdict format?
  - What is the difference between a technical failure, uncertainty and an exclusion in the output?

## 10. LangGraph state, nodes and conditional routing
- **Files:** `app/agents/graph.py`; `tests/test_graph.py`.
- **Classes and functions:** `ClaimState`, `Deps`, `audited` (inner `node`), `build_graph` (inner `extract`, `validate`, `retrieve`, `assess`, `human_review`, `route`).
- **Depends on:** `langgraph`, topics 5, 6, 8, 9.
- **Exercises**
  1. Draw the graph from the `add_node`, `add_edge` and `add_conditional_edges` calls. Where does `route` send a rule-settled claim?
  2. Why is `audit` `Annotated[list[dict], operator.add]`? What happens without the reducer?
  3. Offline: add a trivial node after `assess` through `Deps`, with a fake and a test.
- **Interview questions**
  - What is shared state and why does it hold plain dicts?
  - How is conditional routing tested? Why inject `Deps`?

## 11. Checkpointing and recovery
- **Files:** `app/main.py` (`default_graph`, `status_of`, inner `current_status`, `run`, `retry`, `failed_response`), `app/agents/graph.py` (`interrupt_before`, the checkpointer argument); tests `tests/test_graph.py::test_paused_claim_survives_a_restart`, `tests/test_failures.py` (restart and interrupted-claim tests).
- **Depends on:** `langgraph-checkpoint-sqlite`, topic 10.
- **Exercises**
  1. Read the two restart tests and explain what "a new graph on the same database" simulates.
  2. List the five statuses and the exact condition for each in `status_of`.
  3. Explain why a retry does not repeat extraction.
- **Interview questions**
  - What is a checkpoint and when is it written?
  - How do you tell a failed claim from an interrupted one? What duplicate-work risk remains?

## 12. Human-in-the-loop
- **Files:** `app/agents/review.py`, `app/schemas/claim.py` (`HumanDecision`, `FinalOutcome`, `outcome_of`), `app/main.py` (`decide`), `app/agents/graph.py` (`human_review`), `ui/review.py` (decision form); `tests/test_human_review.py`.
- **Functions:** `resolve_decision` (now also records `ai_source`).
- **Depends on:** topics 3, 10, 11.
- **Exercises**
  1. Read the concurrency test and explain why exactly one request wins.
  2. Change the minimum justification length and see which tests fail.
  3. Offline: add a test that accepting a recommendation from `source: rules` records `ai_source == "rules"`.
- **Interview questions**
  - Why accept / override / refer instead of approve / reject?
  - How do you stop two reviewers finalising one claim? What does "preserve the AI recommendation" protect?

## 13. Error handling and retry mechanisms
- **Files:** `app/core/errors.py`, `app/core/retry.py`, `app/core/log.py`, `app/core/llm.py`, `app/agents/graph.py` (`audited`), `app/main.py` (`failed_response`, the `sqlite3.Error` handler); tests `tests/test_failures.py`, `tests/test_resilience_guarantees.py`.
- **Classes and functions:** `PipelineError`, `StepFailure`, `translate`, `retry_call`, `JsonFormatter`, `configure_logging`, `log_event`.
- **Depends on:** topics 4, 10, 11.
- **Exercises**
  1. In `test_resilience_guarantees.py` read the stub-server test. Why use the real SDK against a local stub, and why does it need a dummy key?
  2. Add an error kind for HTTP 529 in `translate`, with tests.
  3. Compute the worst-case number of HTTP requests for one claim and check it against the constants.
- **Interview questions**
  - Why must retries live in exactly one layer?
  - Why is a technical failure never a coverage decision? What is logged and what never is?

## 14. FastAPI and Streamlit
- **Files:** `app/main.py` (`create_app`: `submit`, `retry`, `list_claims`, `get_claim`, `decide`, `health`), `ui/review.py`.
- **Depends on:** `fastapi`, `streamlit`, `httpx`.
- **What the UI shows now:** the assessment source, the confidence labelled "self-reported and uncalibrated", the facts table with source and method, contradictions found by the rules, the questions with their kind, and the suppressed questions with the reason.
- **Exercises**
  1. List each route with its status codes; explain when `409` and `503` occur.
  2. Offline: add `GET /claims/{id}/audit` with a test.
  3. Find in `ui/review.py` the code that tolerates records saved before the new fields existed, and the `plain()` helper. Say what a claim containing `![x](http://evil/p.png)` would do without it, and why this is a rendering safeguard and not prompt-injection protection.
  4. Run the smoke test in `tests/smoke/` (see its README) and add one scenario.
- **Interview questions**
  - Why does the UI contain almost no business logic?
  - What is lost if the API keeps its locks in memory?

## 15. Testing and evaluation
- **Files:** everything under `tests/` (14 files, plus `tests/smoke/`: an integrated smoke test that uses a scripted fake model and Streamlit's test harness, **not** a real browser); `eval/run_all.py` (`Metered`, `main`, `write_report`, the `--tag` option), `eval/uncertainty_eval.py` (`load`, `one_run`, `summarise`, `main`), `eval/adjusted_metrics.py` (`variants`, `NoMeter`), `eval/citation_metrics.py` (`collect`, `compute`, `load_gold`); `data/claims/`, `data/eval/`, `data/eval/label_corrections.json`; `eval/results/MANIFEST.md`.
- **Depends on:** all previous topics.
- **Exercises**
  1. Run `pytest -q` offline (about 15 seconds). Break one rule on purpose and find which test notices.
  2. Read `tests/test_eval_tools.py`. In a **copy**, edit a result file and watch the checksum test fail.
  3. Run `python -m eval.citation_metrics eval/results/regression_old_concurrent.json --label scratch`, compare with the manifest, then delete the scratch file.
  4. Recompute the held-out numbers three ways (original, corrected, excluded) with `adjusted_metrics`.
- **Interview questions**
  - Unit test, guarantee test and evaluation: what is the difference?
  - Why keep original and post-hoc numbers apart, and why record which implementation produced each result?
  - What does the dev / held-out split protect against?

## 16. Docker and CI/CD
- **Files:** `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `.github/workflows/ci.yml`, `requirements.txt`.
- **Depends on:** topics 14 and 15.
- **Exercises**
  1. Run `docker compose config` (checks syntax without a daemon) and explain each volume.
  2. Read the CI workflow. Why does it need no API key, and what broke earlier when a test silently needed one?
  3. Offline: add a CI step that runs `python -m compileall app`.
- **Interview questions**
  - Why is the API key supplied through `env_file` and never baked into the image?
  - What does CI prove here and what does it not? (It has never built the Docker image.)

---

## Where the earlier experimental ideas went
Not part of this implementation; preserved in `~/clainflow_ai_experimental_backup/` for study: the per-exclusion verdict format, the second LLM sample, the LLM-judge citation evaluation, and the comparison script. Read them last, and only after topic 15.
