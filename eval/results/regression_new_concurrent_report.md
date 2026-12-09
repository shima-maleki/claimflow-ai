# ClaimFlow AI: Evaluation report

Run: 2026-12-09 20:09 | model: `claude-sonnet-5-5` | claims: 40 (synthetic, labelled) | one run (LLM output can vary between runs)

## Results against PRD targets

| Metric | Result | Target | |
|---|---|---|---|
| Field extraction accuracy | 100.0% | ≥ 90% | PASS |
| Decision accuracy | 92.5% | ≥ 80% | PASS |
| Decisions with ≥1 policy citation (excl. needs_info) | 100.0% | 100% | PASS |
| Latency per claim (avg / p95) | 10.4s / 13.5s | < 30s | PASS |
| Cost per claim (avg) | $0.0353 | < $0.10 | PASS |

Cost uses $2.00 / $10.00 per million input/output tokens. Average 6065 tokens in, 2313 out per claim; total $1.410.

## By category

| Category | Claims | Decision acc. | Extraction acc. | Flags exact |
|---|---|---|---|---|
| covered | 10 | 90% | 100% | 100% |
| not_covered | 10 | 100% | 100% | 100% |
| partial | 5 | 100% | 100% | 100% |
| edge | 5 | 80% | 100% | 80% |
| hard | 10 | 90% | 100% | 100% |

## Retrieval and citations

- Retrieval recall (coverage + exclusions context, rule clauses excluded): 99%
- Expected clause cited by the assessor (any): 97%

## Failures

**Wrong decisions:**
- `claim_03` (covered): expected `covered`, got `needs_info`. Theft of the insured vehicle is a covered event (A-1.2). It was reported on the day it happened, which is within the 30 days in A-2.3. The $11,500 claimed is under the $15,000 limit in A-2.2, so only the $250 standard ex
- `claim_30` (edge): expected `not_covered`, got `needs_info`. Hitting a fence is accidental collision damage, which A-1.1 covers. It was reported one day after the incident, so A-2.3 is met. The claimant says he "had several drinks" on the night out. A-3.1 excludes cover if the dri
- `claim_35` (hard): expected `not_covered`, got `needs_info`. A collision is covered under E-1.1. The incident happened in Spain, so E-3.7 (no cover outside the country of registration) comes into play. The claim does not say where the vehicle is registered. The plate "LK55 JUP" lo

**Extraction misses:** none

## How to read this

- Data is synthetic and written by the author. Categories `covered`, `not_covered`, `partial` and `edge` are clean cases. Category `hard` adds typos, OCR noise, boundaries and ambiguity.
- One run only. Re-run `python -m eval.run_all` to check stability.
- Rules (expired policy, missing data, late report) never call the LLM, so those claims cost nothing.
