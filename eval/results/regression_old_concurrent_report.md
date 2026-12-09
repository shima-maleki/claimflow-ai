# ClaimFlow AI: Evaluation report

Run: 2026-12-09 20:11 | model: `claude-sonnet-5-5` | claims: 40 (synthetic, labelled) | one run (LLM output can vary between runs)

## Results against PRD targets

| Metric | Result | Target | |
|---|---|---|---|
| Field extraction accuracy | 100.0% | ≥ 90% | PASS |
| Decision accuracy | 100.0% | ≥ 80% | PASS |
| Decisions with ≥1 policy citation (excl. needs_info) | 100.0% | 100% | PASS |
| Latency per claim (avg / p95) | 5.0s / 6.8s | < 30s | PASS |
| Cost per claim (avg) | $0.0121 | < $0.10 | PASS |

Cost uses $2.00 / $10.00 per million input/output tokens. Average 2659 tokens in, 680 out per claim; total $0.485.

## By category

| Category | Claims | Decision acc. | Extraction acc. | Flags exact |
|---|---|---|---|---|
| covered | 10 | 100% | 100% | 100% |
| not_covered | 10 | 100% | 100% | 100% |
| partial | 5 | 100% | 100% | 100% |
| edge | 5 | 100% | 100% | 80% |
| hard | 10 | 100% | 100% | 100% |

## Retrieval and citations

- Retrieval recall (coverage + exclusions context, rule clauses excluded): 99%
- Expected clause cited by the assessor (any): 95%

## Failures

**Wrong decisions:** none

**Extraction misses:** none

## How to read this

- Data is synthetic and written by the author. Categories `covered`, `not_covered`, `partial` and `edge` are clean cases. Category `hard` adds typos, OCR noise, boundaries and ambiguity.
- One run only. Re-run `python -m eval.run_all` to check stability.
- Rules (expired policy, missing data, late report) never call the LLM, so those claims cost nothing.
