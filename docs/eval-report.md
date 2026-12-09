# ClaimFlow AI: Evaluation report

Run: 2026-12-09 13:42 | model: `claude-sonnet-5-5` | claims: 40 (synthetic, labelled) | one run (LLM output can vary between runs)

## Results against PRD targets

| Metric | Result | Target | |
|---|---|---|---|
| Field extraction accuracy | 100.0% | ≥ 90% | PASS |
| Decision accuracy | 97.5% | ≥ 80% | PASS |
| Decisions with ≥1 policy citation (excl. needs_info) | 100.0% | 100% | PASS |
| Latency per claim (avg / p95) | 5.2s / 7.2s | < 30s | PASS |
| Cost per claim (avg) | $0.0122 | < $0.10 | PASS |

Cost uses $2.00 / $10.00 per million input/output tokens. Average 2660 tokens in, 693 out per claim; total $0.490.

## By category

| Category | Claims | Decision acc. | Extraction acc. | Flags exact |
|---|---|---|---|---|
| covered | 10 | 100% | 100% | 100% |
| not_covered | 10 | 100% | 100% | 100% |
| partial | 5 | 100% | 100% | 100% |
| edge | 5 | 100% | 100% | 100% |
| hard | 10 | 90% | 100% | 100% |

## Retrieval and citations

- Retrieval recall (coverage + exclusions context, rule clauses excluded): 99%
- Expected clause cited by the assessor (any): 92%

## Failures

**Wrong decisions:**
- `claim_33` (hard): expected `needs_info`, got `covered`. A third-party car hit the insured vehicle at a junction. That is accidental collision damage under A-1.1. The claim was reported one day after the incident, well within the 30 days in A-2.3. The claimed $3,100 is under t

**Extraction misses:** none

## How to read this

- Data is synthetic and written by the author. Categories `covered`, `not_covered`, `partial` and `edge` are clean cases. Category `hard` adds typos, OCR noise, boundaries and ambiguity.
- One run only. Re-run `python -m eval.run_all` to check stability.
- Rules (expired policy, missing data, late report) never call the LLM, so those claims cost nothing.
