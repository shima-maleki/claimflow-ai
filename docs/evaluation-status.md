# Evaluation status: what exists, what does not, and why

## Summary
**The simplified implementation on branch `simplified/verified-facts` has not been evaluated.** It is covered by offline unit tests only (no API key, no network). No result in this repository was produced by it, and nothing here supports a claim that it improves decision accuracy, citation faithfulness, latency or cost.

The evaluation work stopped because the Anthropic account reached its API usage limit:

> *"You have reached your specified API usage limit. You will regain access on 2027-01-01 at 00:00 UTC."*

Decision taken: **the spending limit will not be raised.** Evaluation is paused until there is budget.

## What results exist, and which implementation produced them
Every saved result is listed in [`eval/results/MANIFEST.md`](../eval/results/MANIFEST.md) with its implementation, configuration, production time, caveats and SHA-256 checksum. Two implementations produced them, **neither of which is the simplified one**:

| Name | What it is |
|---|---|
| **OLD** | the approved code at commit `db8f99a`, before the simplification |
| **EXPERIMENTAL** | an uncommitted implementation with a per-exclusion verdict format and a second LLM sample. It is preserved in `~/clainflow_ai_experimental_backup/` and was **not** adopted |

Files are never edited after they are produced. `tests/test_eval_tools.py` checks every checksum.

## What the preserved results can and cannot tell you
- They describe the OLD and EXPERIMENTAL implementations. They say nothing about the simplified one, which has a different prompt, different checks and no second sample.
- The EXPERIMENTAL runs were tuned against the dev set, which flatters them. The held-out set has only 16 claims, so a difference of one or two runs is not meaningful.
- The 40-claim runs overlapped other jobs, so their latency and cost are indicative only.
- The earlier committed Step 7 report (`docs/eval-report.md`) is the original MVP's single run. A repeat run of the same assessment logic (commit `db8f99a`) later gave 40 of 40, so single misses move between runs.
- **Not available at all:** any LLM-judged measure of whether a cited clause supports its conclusion (citation faithfulness). The judge never completed a run, and it is not part of this implementation.

Deterministic citation measures *are* available offline (`eval/citation_metrics.py`): presence, validity, role, and answer-key precision and recall. On saved results, the simplified role check flagged **0 of 145** real definitive AI answers, so it did not falsely reject answers the earlier systems gave. Those answers never broke the rules, so only the unit tests exercise the failure paths.

## Data defects and the disputed label (preserved, not corrected)
- **Generator bug:** the report day was capped at 28, so three claims (`d06`, `h04`, `h11`) have a report date before the incident date. For `d06` and `h04` the intended uncertainty was also found in 3 of 3 runs of the experimental implementation, so their results were not inflated by the bug. For `h11` the date contradiction is the only reason for the referral.
- **`h11` label (`covered`) is disputed, not changed.** The proposed `needs_info` was tested against the policy wording: all 10 plausible resolutions of the date contradiction give the same outcome, so the wording alone does not require a referral. Record: `data/eval/label_corrections.json`. Tool: `eval/adjusted_metrics.py` (reads saved results only; a post-hoc calculation, not an evaluation run).
- **Three weak labels** (`claim_03`, `claim_30`, `claim_35`) are analysed in [claim-investigation.md](claim-investigation.md) and set out for your own review in [manual-review-claims.md](manual-review-claims.md). They are **not** changed.
- **Plan (decision D7):** keep these files unchanged; create a corrected dataset version when evaluation resources exist.

## What is missing

| Missing | Why it matters |
|---|---|
| Any evaluation of the simplified implementation | nothing can be said about its accuracy, cost or latency |
| An alternating, sequential run of old and simplified code | fair latency and cost, and mean, standard deviation, minimum and maximum |
| Repeated 40-claim passes | the single misses seen so far are not known to be stable |
| A corrected dataset version | removes the known defects from future results |
| An LLM-judged citation faithfulness measure | the question "does the clause really support the conclusion" is unanswered |

## How to evaluate the simplified implementation later
Rules: run one system at a time; run the held-out set **once** per implementation and look only at aggregates; add a manifest row for every new file naming the implementation by commit SHA; never overwrite a result.

```
python -m eval.run_all --tag simplified_1                       # the 40 claims, one pass
python -m eval.uncertainty_eval --set dev     --runs 3 --label simplified
python -m eval.uncertainty_eval --set heldout --runs 3 --label simplified
python -m eval.adjusted_metrics heldout eval/results/uncertainty_heldout_baseline.json eval/results/uncertainty_heldout_simplified.json
python -m eval.citation_metrics eval/results/regression_simplified_1.json --label metrics_simplified_regression
```
To compare fairly with the old code, extract it separately (`git archive db8f99a | tar -x -C <dir>`), copy the `eval/` scripts and `data/`, and run it the same way with nothing else running.

**Cost.** The old system measured about $0.012 per claim. The simplified prompt is longer (the facts block, the section tags) and its answer carries questions, so expect somewhat more; I have **not measured it**. The whole set of 127 runs (40 + 39 + 48) would plausibly cost a few dollars: a rough estimate, not a measurement. Check your remaining budget first.
