# Provenance of the evaluation results in this directory

> **No evaluation has been run on the simplified implementation on branch `simplified/verified-facts`. It has not been evaluated.**
> Every file below was produced by a **different** implementation (named in the table). Nothing here supports a claim that the simplified implementation improves decision accuracy, citation faithfulness, latency or cost.

Files are never edited after they are produced. The SHA-256 column lets you check that, and `tests/test_eval_tools.py` does.

## Which implementation produced what

- **OLD**: the approved code at commit `db8f99afe6961cc4e1e7f74119875cd61c238ad3`, before the simplification and before the experimental work. The 40-claim run used an extracted copy of that commit plus the evaluation scripts. The two uncertainty baselines ran from the working tree at that commit, whose only uncommitted change at the time was the addition of optional fields to `LabelledClaim` (no behavioural change).
- **EXPERIMENTAL final**: an uncommitted implementation with a per-exclusion verdict format and a second LLM sample. It is **not** the simplified implementation. Source fingerprints (SHA-256, first 16 characters): `app/agents/assess.py` `aa5891b3cf77aea2`, `app/agents/verify.py` `dfda60c374fa818f`, `app/schemas/claim.py` `67260940593ba362`. The backup `~/clainflow_ai_experimental_backup/` holds it (`tracked-changes.patch` `f36c01135b13bc0d`, `untracked-files.tgz` `6dabd22cd624c9ac`; refreshed after these runs, with the application code unchanged since them).
- **EXPERIMENTAL intermediate**: an earlier state of the same code, not preserved separately.

**About the scripts.** The uncertainty results below were produced by a version of `eval/uncertainty_eval.py` that ran 4 runs in parallel threads. The committed script runs them one at a time to keep it simple; the decision logic and the output format are identical, so only the speed differs.

All Anthropic calls used model `claude-sonnet-5-5` with the SDK's default sampling settings, a 60 s request timeout and 2 SDK retries.

## Files

| File | SHA-256 (first 16) | What it is | Produced by | Configuration | Produced (UTC) | Caveats |
|---|---|---|---|---|---|---|
| `regression_old_concurrent.json` | `4398f9f1f6adf9c8` | 40 claims, one pass, full assessments | OLD: approved code at commit `db8f99a` | claude-sonnet-5-5, 1 run per claim, sequential within the run, assessment_samples n/a (1 call), max_tokens 1024 | 2026-12-09 20:14 | Latency and cost are indicative only: this run overlapped other jobs. |
| `regression_old_concurrent_report.md` | `79c4eac7d6baac8c` | generated text report of the file above | OLD: approved code at commit `db8f99a` | same | 2026-12-09 20:14 | same caveat |
| `regression_new_concurrent.json` | `58cd3a794a764123` | 40 claims, one pass, full assessments | EXPERIMENTAL final: uncommitted per-exclusion-verdict assessor with 2 samples (fingerprints below) | claude-sonnet-5-5, 1 run per claim, assessment_samples=2, max_tokens 2048 | 2026-12-09 20:10 | Latency and cost are indicative only (overlapped other jobs); one 60 s outlier is unexplained. |
| `regression_new_concurrent_report.md` | `dda31958d1b25e7d` | generated text report of the file above | EXPERIMENTAL final: uncommitted per-exclusion-verdict assessor with 2 samples (fingerprints below) | same | 2026-12-09 20:10 | same caveat |
| `uncertainty_dev_baseline.json` | `8b6e0a5ae56c9e92` | dev set, 13 claims x 3 runs; decisions and cited clause ids only | OLD: approved code at commit `db8f99a` | claude-sonnet-5-5, 4 worker threads, max_tokens 1024 | 2026-12-09 16:29 | No assessments were saved by this run. |
| `uncertainty_heldout_baseline.json` | `97587feae6ed7588` | held-out set, 16 claims x 3 runs; decisions and cited clause ids only | OLD: approved code at commit `db8f99a` | same | 2026-12-09 19:45 | As run, `h11` carried its original label `covered` (disputed, see data/eval/label_corrections.json). |
| `uncertainty_dev_v1.json` | `13e21e894afa22f9` | dev set, 13 claims x 3 runs | EXPERIMENTAL intermediate: the same code earlier, one sample, before the sampling and the plausibility sentence were added; not preserved separately | claude-sonnet-5-5, 4 worker threads, assessment_samples=1 | 2026-12-09 19:49 | The dev set was used while tuning the experimental design: it flatters the experimental system. |
| `uncertainty_dev_v2.json` | `443d6716ce54fb01` | dev set, 13 claims x 3 runs, full assessments | EXPERIMENTAL final: uncommitted per-exclusion-verdict assessor with 2 samples (fingerprints below) | claude-sonnet-5-5, 4 worker threads, assessment_samples=2, max_tokens 2048 | 2026-12-09 19:54 | Dev set: tuned against, so it flatters the experimental system. |
| `uncertainty_heldout_v2.json` | `35c4e66f0e18b291` | held-out set, 16 claims x 3 runs, full assessments | EXPERIMENTAL final: uncommitted per-exclusion-verdict assessor with 2 samples (fingerprints below) | same | 2026-12-09 19:56 | Run once. `h11` carried its original label `covered`. Not tuned against, but only 16 claims. |
| `citation_old_det.json` | `e8bb0218d4d52873` | deterministic citation measures on `regression_old_concurrent.json` | OLD: approved code at commit `db8f99a` (data); the earlier experimental script `citation_eval.py --no-judge` (tool) | no API calls | 2026-12-09 20:15 | The judge-based parts never ran (API usage limit). |
| `citation_new_det.json` | `505ba6c52e1d2d59` | deterministic citation measures on `regression_new_concurrent.json` | EXPERIMENTAL final: uncommitted per-exclusion-verdict assessor with 2 samples (fingerprints below) (data); the earlier experimental script `citation_eval.py --no-judge` (tool) | no API calls | 2026-12-09 20:15 | The judge-based parts never ran (API usage limit). |
| `citation_metrics_old_regression.json` | `b0c199389079b524` | deterministic citation measures on `regression_old_concurrent.json` | OLD: approved code at commit `db8f99a` (data) | no API calls; recomputed offline by `eval/citation_metrics.py` (simplified tooling) from the saved file named in the first column of its inputs | 2026-12-09 20:59 (recomputed) | Reproduces `citation_old_det.json` exactly for presence, validity, recall and precision. |
| `citation_metrics_new_regression.json` | `b42488bbc7d90a39` | deterministic citation measures on `regression_new_concurrent.json` | EXPERIMENTAL final: uncommitted per-exclusion-verdict assessor with 2 samples (fingerprints below) (data) | no API calls; recomputed offline by `eval/citation_metrics.py` (simplified tooling) from the saved file named in the first column of its inputs | 2026-12-09 20:59 (recomputed) | Reproduces `citation_new_det.json` exactly for presence, validity, recall and precision. |

## Not included

- `INVALID_api_usage_limit/` (in the experimental tree only): a planned alternating old/new protocol whose every row is a technical failure caused by the API usage limit. No claim was evaluated.
- The LLM-judge citation evaluation (relevance and faithfulness) and the comparison script: never completed, deferred.
