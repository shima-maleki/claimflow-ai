# Evaluation protocol for the current implementation

**Status: prepared, not run.** No real-model evaluation of the current implementation exists. The API account is capped until 2027-01-01.
Everything below is tested offline with fakes ([tests/test_eval_run_all.py](../tests/test_eval_run_all.py) and friends).

## Protection of historical results
- `python -m eval.safeguards` checks that every historical result, the Step 7 report and the original datasets are byte-for-byte as recorded in
  `eval/historical_checksums.json` (a test runs the same check in CI).
- The evaluation scripts refuse to write into those locations. New results go only to `eval/results_current/<run-id>/`.
- A run id can be used once. Each run holds `results.json`, `report.md`, `metadata.json` (commit, dirty flag, dataset checksum, model, prices,
  budget, spend, versions, command) and `CHECKSUMS.sha256`; files are made read-only and `python -m eval.runstore` re-checks them.
- A run needs a clean working tree (or `--allow-dirty`, which is recorded), so it can be reproduced from its commit.

## Spending safeguards (paid runs)
- `--budget-usd` is **required**. Before each call the guard adds a worst case (estimated input plus the full `max_tokens` output) to what has been
  spent, and refuses a call that could pass the budget. The run then stops, says so in its report and metadata, and is not scored as failures.
- `--max-calls` and `--max-claims` allow a small dry run first. Not covered: the SDK's internal retries of failed requests (mostly not billed).
- Check the price constants in `eval/run_all.py` against the current price list before a run.

## Metrics
| Metric | Where | Cost |
|---|---|---|
| Extraction accuracy (by field) | `eval.run_all` | paid |
| Decision accuracy with a 95% Wilson interval, confusion matrix, unsafe-`covered` count | `eval.run_all` | paid |
| Pipeline reliability: technical failures by kind, fallback rate, rules-decided rate | `eval.run_all` | paid |
| Latency, cost per claim | `eval.run_all` (sequential) | paid |
| Run-to-run stability and uncertainty handling | `eval.uncertainty_eval` | paid |
| Recall@K, Precision@K, hit rate, MRR | `eval.retrieval_eval` | free, local |
| Citation correctness (presence, validity, role, answer-key recall and precision) | `eval.run_all` report, `eval.citation_metrics` | free on saved results |
| **Faithfulness** (does the cited text support the reasoning?) | `eval.faithfulness` | paid judge, plus a human sample |

**Citation correctness is not faithfulness.** The first checks that a cited clause exists and is the right kind. Only the second asks whether the text supports
the conclusion. Faithfulness needs the judge **and** your own labels on the same sample (the sheet is blind), and its agreement (raw and Cohen's kappa)
must be reported next to any judge number. A judge from the same model family as the assessor is biased toward its answers.

## Contested claims and dataset v2
Decisions recorded 2026-12-29 (see [data/eval_v2/label_overlay.json](../data/eval_v2/label_overlay.json)): `claim_35` changes to `needs_info` in **v2 only**; `claim_03`, `claim_30` and `h11` are **contested** (original label kept); `d06` and `h04` are kept.
Every run on `--dataset-version v2` reports accuracy three ways with explicit denominators: **all claims (the headline)**, **excluding contested claims**, and **contested claims only**. The contested list is fixed in the overlay file before any run, its hash is recorded
in the run metadata, and a test checks that it does not depend on results. A technical failure counts as wrong in every line. v1 runs have no contested claims. Both datasets keep their own results; never compare a v1 number with a v2 number as if they used the same labels.

## Datasets and splits
See [data/eval_v2/README.md](../data/eval_v2/README.md). The original labels are never edited; approved corrections go into a versioned overlay.
Disputed and weak labels are listed in [data/eval_v2/PROPOSED_LABEL_CHANGES.md](../data/eval_v2/PROPOSED_LABEL_CHANGES.md) for the owner's decision.
The held-out split needs `--confirm-heldout`; do not change the application in response to it.

## Order of a real evaluation (after 2027-01-01 and a budget decision)
1. `--max-claims 3` dry run. 2. The 40-claim run. 3. Repeat runs for stability. 4. Uncertainty sets. 5. Faithfulness sample, your labels first, then the judge.
Estimated total about $4 (range $3 to $6.50); see the completion plan. Historical and current results are reported separately.
