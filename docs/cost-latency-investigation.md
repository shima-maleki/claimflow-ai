# Offline investigation: can conditional verification reduce LLM calls, cost and latency?

> **Status: research note on the EXPERIMENTAL implementation.** No API calls were made. **Outcome of the decisions that followed:** the second LLM sample was removed from the simplified implementation (decision D6), and the compact verdict format was deferred (D4). The simplified implementation has not been measured, so none of the projections below applies to it. Numbers come from saved runs (`eval/results/regression_*_concurrent.json`, `uncertainty_*_v1.json`, `uncertainty_*_v2.json`). Costs use Sonnet 5.5 list price ($2 / $10 per million input / output tokens). The saved runs overlapped with other jobs, so **latency values are indicative only**.

## What "verification" currently costs
There are two layers, with very different costs.

| Layer | What it is | Cost at run time |
|---|---|---|
| **1. Deterministic checks** (`verify.py`) | plain Python: every exclusion has a verdict, quotes are really in the claim, uncertainty can only end as `needs_info`, cited clauses have the right role | **free**, microseconds |
| **2. Agreement sampling** (`assess.py`) | two independent LLM assessments in parallel; if they disagree, the claim becomes `needs_info` | **a whole extra LLM call per claim** |

So the question is really about layer 2 and about how much text the model has to write.

## Where the money goes (per LLM-assessed claim, one pass)

| Part | Input tokens | Output tokens | Cost |
|---|---|---|---|
| Extraction (measured from the 4 rule-settled claims) | 1,110 | 221 | $0.0044 |
| Old assessment (1 call) | 1,722 | 508 | $0.0085 |
| **New assessment, per sample** | ≈ 2,753 | ≈ 1,162 | ≈ **$0.0171** |
| New assessment, 2 samples | 5,506 | 2,324 | $0.0343 |
| **Old total / New total** | 2,831 / 6,615 | 730 / 2,545 | **$0.0130 / $0.0387** |

The added **$0.0257** per claim splits into: the second sample **$0.0171 (67%)** and the richer per-sample structure **$0.0086 (33%)**. Rule-settled claims (expired policy, missing data and so on) cost only the extraction, $0.0044.

## What drives latency
Latency tracks **output tokens of one sample**, not the number of samples, because the samples run in parallel:
- old system: 7.1 s per 1,000 output tokens (r = 0.92, n = 36);
- new system: 3.9 s per 1,000 *total* output tokens, which is **≈ 7.8 s per 1,000 tokens of one sample** (r = 0.99, n = 35).

So the second sample costs money but almost no time. The longer per-sample answer (+654 tokens ≈ +5 s) costs both. One claim took 60.1 s, equal to the request timeout; the cause is unexplained and the run overlapped other work.

## Why verdicts are expensive, and a cheaper shape
The per-exclusion verdicts are **45% of the assessment's characters** (a proxy for tokens). Most are `not_triggered` and say nothing. A compact form (a full record only for `triggered` / `undetermined`, bare clause ids for the rest) would be **18% of that part**, an estimated **36% reduction in assessment output**: about 420 tokens, **$0.004 and ≈ 3.3 s per sample**. These are character-based estimates, not measured tokens.

## Options, with projected cost per LLM-assessed claim
Projections are arithmetic on the measured parts above. They are **not measurements of quality**.

| Option | Cost | vs now | Latency | What we do not know |
|---|---|---|---|---|
| **A. Now:** 2 samples, full verdicts | $0.0386 | - | baseline | |
| **B. 1 sample, full verdicts** | $0.0215 | -44% | about the same | whether the agreement check prevented any error (see below) |
| **C. Second sample only if the first answer is definitive** | $0.0362 (14% needs_info) to $0.0292 (55%) | -6% to -24% | **worse**: the second call can no longer run in parallel (+one call, roughly 4 to 9 s, for most claims) | real needs_info share in production |
| **D. 2 samples, compact verdicts** | $0.0302 | -22% | about -3 s | whether compact verdicts hurt reliability |
| **E. 1 sample, compact verdicts** | $0.0173 | **-55%** | about -3 s | the same two unknowns |
| **F. Second opinion from a much cheaper model (Haiku 5.5, $0.10 / $0.50)** | $0.0224 | -42% | about the same | untested; its judgement quality is unknown |

The needs_info share in my own sets is 14% on the 40-claim set and **54-56% on the uncertainty sets**, which are ambiguity-heavy by construction. Real traffic is unknown, so option C's saving is probably at the low end.

## Is the second sample worth it? What the data says
- Dev set, 39 runs each: structure with **1 sample** gave 1 wrong decision; structure plus **agreement sampling** gave 0. **Fisher exact p = 1.00**: no evidence either way.
- On the held-out set there is no 1-sample run of the new structure, so the improvement there cannot be attributed to sampling or to the structure.
- The sampling feature is about **34 lines of code**, but it brings threads, context propagation and a reconciliation rule, and it is **44% of the new per-claim cost**.

## What cannot be concluded offline
The saved results contain only the *reconciled* answer, not each sample. So I cannot simulate "skip the second sample when the first looks safe", and I cannot test any risk-signal rule (low confidence, high amount, flags). Model confidence is no help here anyway: on held-out it was 0.83 when right and 0.83 when wrong.

## Recommendations at the time (see the outcome above)
1. **Make `assessment_samples=1` the default** (a one-line setting). It removes 44% of the cost and the least-evidenced complexity. Keep the code only if you want to study it; otherwise delete it, since the behaviour is easy to explain without it.
2. **Keep layer 1** (deterministic verification). It is free, pure functions, fully testable, and it is the part you can explain in two minutes.
3. **Try the compact verdict format** (options D/E) when budget allows.
4. **Record each sample's output in the evaluation results**, so that "conditional verification" can be simulated offline next time at zero cost.
5. **Drop the `low_confidence` check**: confidence carries no signal here, and the check only adds code.

## Experiment to run when there is budget (not now)
Run 29 uncertainty claims x 3 runs for options B, E and F. At about $0.022 / $0.017 / $0.022 per claim that is roughly **$1.9 + $1.5 + $1.9 ≈ $5**, plus the 40-claim regression for each (≈ $0.9 each). Decide first which question matters most; I would start with B versus E.
