# Decisions D1 to D7 for your review

> **Status: DECIDED.** The original options and reasoning are kept below for reference. All numbers come from saved results or the repository, and none of the decisions rests on a proven improvement: the evaluation is incomplete (API usage limit).

## Outcomes

| # | Decision taken | How it is implemented on `simplified/verified-facts` |
|---|---|---|
| D1 | **B**: a fresh branch from the approved commit `e21fe3b` | this branch; the experimental work stays in the backup |
| D2 | **A**: record contradictory dates and show them to the reviewer; never force a decision | the `dates_consistent` fact in `validate.py`; shown in the UI; unit-tested to force nothing |
| D3 | **B**: add the assessment source, make confidence optional, remove the 0.7 warning, label confidence as self-reported and uncalibrated; stay backward compatible | `Assessment.source`, optional `confidence`, UI changes, a test that no decision code reads confidence, legacy records still load |
| D4 | **Defer** the per-exclusion verdict format | not built; four checks that depend on it are not built either (see `docs/architecture.md`) |
| D5 | **B**: preserve verified datasets, scripts and valid results, with exact provenance | `data/eval/`, `eval/`, `eval/results/MANIFEST.md` with checksums, tests that lock them |
| D6 | **B**: remove the second LLM sample (differs from my recommendation to keep it off by default) | no sampling code or setting; preserved in the experimental backup |
| D7 | **A now, C later**: keep the original datasets, document the generator defects, create a corrected version when evaluation resources exist | files untouched; documented in `data/eval/label_corrections.json` and `docs/evaluation-status.md` |

| # | Decision | My recommendation |
|---|---|---|
| D1 | Which branch to build on | **B** a fresh branch from the approved branch |
| D2 | A report date before the incident date | **A** surface it as a contradictory fact |
| D3 | What confidence means in the code and UI | **B** add `source`, make confidence optional, relabel |
| D4 | Full or compact verdict format | **A** keep the full format until evaluated |
| D5 | What evaluation tooling and results to commit | **B** the minimal verified set |
| D6 | The second LLM sample | **A** keep the code, default off, with a sunset rule |
| D7 | The generator bug in three claims | **A** leave as is now, **C** correct in a new version later |

---

## D1. Which branch to build the simplified work on

**Problem.** The current experimental branch holds uncommitted work with 358 app/UI lines, 381 test lines and 608 lines of evaluation tooling, some of it never run to completion. The approved work is now on `improve/hitl-and-error-handling` (`e21fe3b`, after the CI fix).

**Options**
- **A.** Keep working on `improve/uncertainty-and-citations` and delete what you do not want.
- **B.** Create a fresh branch from the approved branch and re-write only the selected pieces, using the backup patch as a reference.
- **C.** Cherry-pick hunks from the backup patch onto a fresh branch.

**Recommended: B.**

**Technical reasoning.** The experimental tree mixes decided-against code (the confidence check, the judge, the comparison script) with kept code, and it was written before the decisions were made. Starting from the approved base means every line in the new diff is there because you chose it, and every commit can be run and tested on its own. Option C risks dragging in hidden coupling (for example, `assess.py` was rewritten as a whole, so hunks do not separate cleanly).

**Benefits and trade-offs.** Benefits: a diff you can read in one sitting; clean history; each piece has tests written first. Trade-off: you re-type roughly 300 lines, and you might forget a detail; the backup and the 153 existing tests are the safety net. The old branch stays untouched as a reference.

**Implementation complexity.** Low to medium. It is mostly careful transcription with changes, not new design.

**Impact on reliability, cost and latency.** Reliability: positive (smaller surface, tests first). Cost and latency: none at run time.

**Learning value.** High. Re-implementing from a clear plan is the closest thing to "rebuilding it independently", which is your stated goal.

---

## D2. A report date that is before the incident date

**Problem.** Three claims (`d06`, `h04`, `h11`) contain this impossible combination because of a bug in my data generator. The deterministic rules do not check for it today. Real claims could contain it too (a typo, or a fraud signal).

**Evidence.**
- The model **reported the date problem on its own in 9 of 9 runs** on these three claims.
- I tested all 10 plausible resolutions of the contradiction in `h11` against the policy rules: every one gives the same outcome, so **the policy wording does not require a referral**. It is a data-integrity matter, not a coverage matter.

**Options**
- **A.** Record it as a *contradictory* fact, show it to the assessor and to the handler, but do not force a referral.
- **B.** Add a rule that forces `needs_info` whenever the report date is before the incident date.
- **C.** Do nothing (current behaviour).

**Recommended: A.**

**Technical reasoning.** B turns an operational preference ("never trust impossible dates") into a coverage rule, and it would make the disputed `h11` label deterministically `needs_info`. A keeps the principle that rules state facts and the human decides, while making the contradiction visible even if the model misses it (today it depends on the model noticing). The 9-of-9 result shows the model usually notices, so A mainly adds certainty and transparency, not new behaviour.

**Benefits and trade-offs.** A: visible, deterministic, no forced outcome; trade-off: a handler can still ignore it. B: strict, auditable, cheaper (no LLM call for those claims); trade-off: it is a policy choice you would have to defend, and it changes how one evaluation label is scored. C: no work; trade-off: the contradiction is only as visible as the model's attention.

**Implementation complexity.** A: small (one fact, one UI line, truth-table tests). B: small (one rule and tests). C: none.

**Impact on reliability, cost and latency.** A: reliability up (never hidden), cost and latency unchanged. B: reliability up in the strict direction, cost and latency down for the affected claims (no LLM call). C: unchanged.

**Learning value.** A teaches the fact model and the idea of surfacing without deciding. B teaches rule precedence and the difference between a business policy and a coverage rule. Both are good interview material; A is the more nuanced one.

---

## D3. What "confidence" means in the code and the UI

**Problem.** Confidence is asked of the model and displayed, but it carries no signal: on the held-out set it was **0.83 when the answer was right and 0.83 when it was wrong**. The code also uses it as a *flag*: rule-made assessments get `1.0` and fallbacks get `0.0`, and the evaluation code detects "made by the LLM" with `confidence < 1.0`. The approved UI shows a progress bar and a "low confidence" warning below 0.7, which implies calibration.

**Options**
- **A.** Leave it as it is.
- **B.** Add an explicit `source` field (`rules`, `llm`, `fallback`), make `confidence` optional (empty when the model did not produce it), remove the 0.7 warning, and label the number "model self-reported, not calibrated".
- **C.** Stop asking the model for confidence at all.

**Recommended: B.**

**Technical reasoning.** You asked to keep confidence for analysis but not to treat it as calibrated. B does exactly that and also removes the misuse of numbers as flags. C throws away the data that will let you study calibration later and saves only a handful of output tokens. A leaves a number that looks meaningful and is not.

**Benefits and trade-offs.** Benefits: no fake probabilities; clearer detection of the assessment source; honest UI. Trade-offs: it changes the approved UI (so it needs your approval), and a handler loses a weak visual cue. Old saved states stay readable because an optional field accepts the old numbers.

**Implementation complexity.** Low: about 20 lines across the schema, assessor, UI and evaluation code, plus a test that no decision code reads confidence.

**Impact on reliability, cost and latency.** Reliability up (removes a misleading signal and a fragile detection hack). Cost and latency: none.

**Learning value.** High for a junior engineer: calibration versus self-reported confidence, why sentinel values are an anti-pattern, and schema evolution without breaking stored data.

---

## D4. Full or compact per-exclusion verdict format

**Problem.** The assessor writes a verdict for every exclusion clause. Measured: these verdicts are about **45% of the assessment's characters** and account for much of the **+654 output tokens per sample** (roughly +5 s and +$0.009 per sample). A compact form (a full record only for `triggered` or `undetermined`, bare clause ids for the rest) would be an estimated **36% smaller** (character-based estimate, not measured tokens).

**Options**
- **A.** Keep the full format until an evaluation can compare the two.
- **B.** Switch to the compact format now.
- **C.** Remove the verdicts and return to the original assessment format.

**Recommended: A** (this matches your decision to defer the compact format).

**Technical reasoning.** The deterministic verification checks completeness (every exclusion has a verdict) and grounded quotes, and it depends on the verdict structure. Changing the format changes the parser, the checks and the prompt together, and I cannot measure whether it hurts reliability without API budget. C would remove the explicit uncertainty states, which is where the measured benefits came from.

**Benefits and trade-offs.** A: maximum explicitness and a known baseline; trade-off: cost and latency stay higher than necessary until the evaluation is possible. B: cheaper and faster; trade-off: unmeasured reliability risk and a larger change. C: simplest code; trade-off: loses the structure.

**Implementation complexity.** A: none now. B: medium later (parser, verification, prompt, tests, a before/after comparison). C: medium (removal and re-tests).

**Impact on reliability, cost and latency.** A: reliability highest, cost and latency as now. B: unknown reliability, cost about -$0.004 per sample, latency about -3 s per sample (estimates). C: reliability back to the original, cost and latency back to the original.

**Learning value.** High: it teaches that output tokens drive cost and latency, and that you measure before you optimise.

---

## D5. What evaluation tooling and results to commit

**Problem.** The experimental tree has 29 new labelled claims (dev and held-out), a label-corrections record, and four scripts: `uncertainty_eval.py` (123 lines), `adjusted_metrics.py` (52), `citation_eval.py` (177, including an LLM judge that never ran), and `compare.py` (154, which needs files that do not exist). The valid result files plus datasets are about **876 KB**. Evaluation is incomplete.

**Options**
- **A.** Commit everything.
- **B.** Commit the verified minimum: datasets, `label_corrections.json`, `uncertainty_eval.py`, `adjusted_metrics.py`, a small **deterministic** citation script (presence, validity, role, answer-key precision and recall), and the valid result files; leave the judge and `compare.py` uncommitted.
- **C.** Commit no evaluation tooling or results.

**Recommended: B.**

**Technical reasoning.** Everything that has run and been checked is kept, so every published number can be reproduced and every original result is preserved. The judge and the comparison script have never completed a run, so committing them would present unverified code as part of the project, and they conflict with your decision to defer LLM-based verification.

**Benefits and trade-offs.** Benefits: a reproducible, honest evaluation story with no dead code. Trade-offs: the judge-based citation measures are not in the repository (they are in the backup), and about 0.8 MB of JSON is added.

**Implementation complexity.** Low: curating files and writing the small deterministic script (about 50 lines).

**Impact on reliability, cost and latency.** None at run time. Evaluation cost: running the committed scripts costs API budget only when you choose to run them.

**Learning value.** High for evaluation hygiene: separate dev and held-out sets, keep original and post-hoc numbers apart, never overwrite results.

---

## D6. The second LLM sample (agreement check)

**Problem.** Two independent assessments run in parallel; if they disagree, the claim becomes `needs_info`. Measured: **44% of the new per-claim cost**, almost no added time (parallel), about 34 lines of code, 6 tests and a 9-line test override. **No evidence it helps**: 1 wrong decision without it versus 0 with it, in 39 runs each (Fisher exact p = 1.00).

**Options**
- **A.** Keep the code, default off, with a sunset rule: delete it if the next evaluation shows no benefit.
- **B.** Delete it now.
- **C.** Keep it on by default.

**Recommended: A**, because it is the decision you already took (optional, off by default) and it costs nothing at run time when off. B is a fully defensible alternative if your top priority is a small codebase you can explain end to end.

**Technical reasoning.** Disagreement between independent samples as a signal of uncertainty is a standard technique (self-consistency), and being able to turn it on later is useful. But unproven options add code to read, test and explain. The sunset rule keeps the option from lingering.

**Benefits and trade-offs.** A: free option value, a real interview topic; trade-off: threads, context propagation and a reconciliation rule to understand, and unmeasured benefit. B: simplest; trade-off: you would rebuild it if the evaluation later justified it. C: highest cost for an unproven effect, not recommended.

**Implementation complexity.** A: tiny (change the default from 2 to 1 and delete the override fixture). B: tiny (delete about 34 lines and 6 tests). C: none.

**Impact on reliability, cost and latency.** Off: cost and latency fall by the second sample (about -$0.017 per assessed claim); reliability depends on whether the check was really helping (unknown). On: as measured.

**Learning value.** A and B differ. With A you can learn ensembling, concurrency and contextvars on a small, tested example; with B you keep your attention on the core flow.

---

## D7. The generator bug in three claims

**Problem.** My generator capped the report day at 28, so for incidents on day 30 or 31 the report date is *before* the incident (`d06`, `h04`, `h11`).

**Evidence.** The new system flagged the date problem in all 9 runs on these claims. For `d06` and `h04` the **intended** uncertainty (the vehicle-use clause, and the missing cause) was also found in 3 of 3 runs, so their `needs_info` result was **not** inflated by the bug. For `h11` the date contradiction is the **only** reason for the referral, and its label is disputed.

**Options**
- **A.** Leave the files exactly as they are and document the defect.
- **B.** Fix the dates in place.
- **C.** Create corrected copies as a new dataset version, keep the originals, and use the new version only for future evaluations.

**Recommended: A now, and C when you have evaluation budget.**

**Technical reasoning.** Changing the files in place (B) would make every saved result impossible to reproduce and would break your rule to preserve original results. Leaving them (A) keeps the evidence intact, and the check above shows the defect does not distort the two ambiguous claims. A corrected version (C) is the clean way to remove the defect when a new evaluation is run.

**Benefits and trade-offs.** A: reproducible; trade-off: a known defect remains in version 1 (documented). C: clean data going forward; trade-off: re-running costs roughly $2 per system variant (a later decision). B: tidy files; trade-off: it silently invalidates the past.

**Implementation complexity.** A: none. C: small (fix the generator, regenerate under new ids). B: small, but harmful.

**Impact on reliability, cost and latency.** None on the product. Evaluation cost: A none; C about $2 per variant when run.

**Learning value.** High: dataset versioning and immutable evaluation data are habits that distinguish careful engineers.
