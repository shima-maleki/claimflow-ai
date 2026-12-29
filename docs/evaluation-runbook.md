# Final real-model evaluation: commands, budget and rules

**Status: prepared, NOT run.** No paid call has been made for the current implementation. The API account is capped until 2027-01-01 and you decided not to raise it. Everything below is for you to approve and run after that date.
The tooling is tested offline ([evaluation-protocol.md](evaluation-protocol.md)). Historical results stay in `eval/results/`, untouched; every current result goes to `eval/results_current/<run-id>/`, sealed and checksummed.

## Preconditions (all must be true)
1. **Date and money.** It is after 2027-01-01; you have raised or replaced the account limit on purpose; the Anthropic console shows the model and its **current prices**, and they match `PRICE_IN` and `PRICE_OUT` in `eval/run_all.py` ($2.00 and $10.00 per million tokens, Sonnet 5.5 as recorded). If they differ, change the two constants **in a commit before the run**, never during it.
2. **Code.** The commit under test is chosen and committed (the merged `main`, or the tagged release). `git status` is clean (the runner refuses otherwise). `python -m pytest -q`, `python -m eval.safeguards` and `python -m eval.runstore` all pass.
3. **Key.** `ANTHROPIC_API_KEY` is in your own `.env` (git-ignored). It is never pasted into a command, a log or a commit.
4. **Dataset.** You have decided the dataset version: **v2** (the approved label changes and the contested list) is recommended; v1 is the unmodified original. Never compare a v1 number with a v2 number as if the labels were the same.
5. **Held-out discipline.** The held-out split (16 claims) is run **once per implementation**, after the application is final. Do **not** change prompts, rules or checks in response to its results; if you do, it is no longer held out for the changed version.
6. **A hard ceiling.** Set the account spending limit to **$10** for this exercise. The per-run `--budget-usd` guards below are a second line of defence, not a replacement.

## Commands (in this order; stop and read the report after each)
```bash
# 0. Dry run: 3 claims, tiny budget. Checks the key, the prices, the report and the sealing.
python -m eval.run_all --run-id dry-001 --budget-usd 0.25 --max-claims 3 --dataset-version v2

# 1. The main pass: 40 claims, one run, in order (sequential, so latency is meaningful)
python -m eval.run_all --run-id main-001 --budget-usd 2 --dataset-version v2

# 2. Two repeat passes (run-to-run stability; one run is not an estimate)
python -m eval.run_all --run-id main-002 --budget-usd 2 --dataset-version v2
python -m eval.run_all --run-id main-003 --budget-usd 2 --dataset-version v2

# 3. Uncertainty handling: three runs of every claim
python -m eval.uncertainty_eval --set dev --runs 3 --run-id unc-dev-001 --budget-usd 1.5
python -m eval.uncertainty_eval --set heldout --runs 3 --run-id unc-heldout-001 --budget-usd 1.5 --confirm-heldout   # ONCE

# 4. Faithfulness: prepare a blind sample, label it YOURSELF first, then run the judge, then compare
python -m eval.faithfulness prepare --results eval/results_current/main-001/results.json --name faith-001 --n 30
#    copy eval/results_current/faith-001/human_sheet_TEMPLATE.csv to eval/human_labels/faith-001.csv and fill in human_label
#    (supported | partially_supported | unsupported) for all 30 rows, BEFORE looking at any judge verdict (about an hour)
python -m eval.faithfulness judge --name faith-001 --budget-usd 0.5
python -m eval.faithfulness agree --name faith-001

# 5. Retrieval (free, local) and checks of the saved evidence
python -m eval.retrieval_eval
python -m eval.runstore ; python -m eval.safeguards
```
Each paid command prints what it spent against its budget, writes the sealed run, and **stops itself** if the next call could pass the budget (it says so in the report and the metadata; a stop is not scored as a failure).
The judge uses the same model family as the assessor, which is biased toward its answers: to use a different judge, set `MODEL_NAME` for the `judge` command only, and state which model judged.

## Budget (estimates, not measurements: the current prompt has never been run)
Basis: the old system measured 2,659 tokens in and 680 out per claim ($0.0121); I assume 3,100 to 3,700 in and 800 to 1,000 out for the current prompt (about $0.014 to $0.017), and allow up to $0.025.

| Step | Calls | Expected | Range | `--budget-usd` cap |
|---|---|---|---|---|
| 0 dry run (3 claims) | 6 | $0.05 | $0.04 to $0.10 | 0.25 |
| 1 main pass (40 claims) | about 80 | $0.65 | $0.50 to $1.00 | 2.00 |
| 2 two repeat passes | about 160 | $1.30 | $1.00 to $2.00 | 2.00 each |
| 3a uncertainty, dev (13 claims x 3) | about 78 | $0.62 | $0.45 to $1.00 | 1.50 |
| 3b uncertainty, held-out (16 claims x 3) | about 96 | $0.77 | $0.55 to $1.20 | 1.50 |
| 4 faithfulness judge (30 items) | 30 | $0.20 | $0.10 to $0.35 | 0.50 |
| **Total** | | **about $3.6** | **$2.7 to $5.7** | caps add up to $9.75 |

Plan for **$10 at most**. Not included: the time to label 30 items, and any re-run after a bug. The old experimental system with two samples cost $1.41 for 40 claims, which is the upper bound for a claim.

## What to do with the results
- Commit `eval/results_current/*` and the human labels in a **separate** commit from any code change; the run metadata names the commit it ran on.
- Add a **"Results of the current implementation"** table to the README **beside, not replacing**, the MVP table. Each row: date, commit SHA, dataset version, number of runs, the denominator, and the 95% interval.
  Report accuracy **all claims (headline)**, **excluding contested** and **contested only**; the confusion matrix; the unsafe-`covered` count; reliability (technical failures, fallback and rules-decided rates); latency and cost per claim; retrieval; citation correctness; and faithfulness **with the human agreement next to it**.
- Say plainly that the data is synthetic, written by one author (the same model family as the system), with 40 + 29 claims, so differences of one or two claims are noise. Make no claim of improvement over the MVP: its numbers came from a different implementation and different run conditions.
- If a run is stopped by the guard, has more than about 5% technical failures, or disagrees wildly with the repeat runs, investigate before reporting anything.
