"""Full evaluation: runs every labelled claim through the real pipeline once and writes
docs/eval-report.md plus eval/results.json.   Run: python -m eval.run_all
"""
import argparse
import json
import statistics
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import chromadb

from app.agents.validate import PERIOD_CLAUSE, REPORT_CLAUSE, load_register
from app.core.config import settings
from app.core.llm import get_client
from app.pipeline import run_pipeline
from app.rag.policy_index import build_index
from app.schemas.claim import Decision, LabelledClaim

# Sonnet 5.5 list price, USD per million tokens (Anthropic model table). Update if the model changes.
PRICE_IN, PRICE_OUT = 2.00, 10.00

FIELDS = ["policy_number", "claimant_name", "vehicle_reg", "incident_date",
          "report_date", "claimed_amount"]  # incident_description is free text, not scored
RULE_CLAUSES = set(PERIOD_CLAUSE.values()) | set(REPORT_CLAUSE.values())
TARGETS = {"extraction": 0.90, "decision": 0.80, "citation": 1.00, "latency_s": 30.0, "cost_usd": 0.10}


class Metered:
    """Wraps the Anthropic client and counts tokens, so the app code needs no changes."""

    def __init__(self, inner):
        self.inner, self.tin, self.tout = inner, 0, 0
        self.messages = self

    def create(self, **kw):
        r = self.inner.messages.create(**kw)
        self.tin += r.usage.input_tokens
        self.tout += r.usage.output_tokens
        return r


def norm(v):
    return v.strip().lower() if isinstance(v, str) else v


def main(tag: str | None = None):
    col, register = build_index(chromadb.EphemeralClient()), load_register()
    client = Metered(get_client())
    claims = [LabelledClaim.model_validate_json(p.read_text())
              for p in sorted(Path("data/claims").glob("claim_*.json"),
                              key=lambda p: int(p.stem.split("_")[1]))]
    rows = []
    for c in claims:
        t, in0, out0 = time.perf_counter(), client.tin, client.tout
        row = {"claim_id": c.claim_id, "category": c.category,
               "expected_decision": c.expected_decision.value}
        try:
            r = run_pipeline(c.raw_text, col, register, client)
            a = r.assessment
            row.update(
                assessment=a.model_dump(mode="json"), extracted=r.extracted.model_dump(mode="json"),
                decision=a.decision.value, decision_ok=a.decision == c.expected_decision,
                reasoning=a.reasoning, cited=[x.clause_id for x in a.citations],
                flags=sorted(f.value for f in a.risk_flags),
                flags_ok=set(a.risk_flags) == set(c.expected_flags),
                field_hits={f: norm(getattr(r.extracted, f)) == norm(getattr(c.expected, f)) for f in FIELDS},
                field_misses={f: [str(getattr(c.expected, f)), str(getattr(r.extracted, f))]
                              for f in FIELDS if norm(getattr(r.extracted, f)) != norm(getattr(c.expected, f))},
                expected_clause_cited=bool(set(c.expected_clauses) & {x.clause_id for x in a.citations})
                if c.expected_clauses else None,
                has_citation=bool(a.citations) if a.decision != Decision.NEEDS_INFO else None,
            )
            want = set(c.expected_clauses) - RULE_CLAUSES
            row["retrieval_recall"] = (len(want & {x.clause_id for x in r.clauses}) / len(want)
                                       if want and r.clauses else None)
        except Exception as e:  # a crash counts as a failed claim, not a stopped evaluation
            row.update(decision="ERROR", decision_ok=False, error=getattr(e, "kind", type(e).__name__), flags_ok=False,
                       field_hits={f: False for f in FIELDS}, field_misses={})
        row["seconds"] = round(time.perf_counter() - t, 2)
        row["tokens_in"], row["tokens_out"] = client.tin - in0, client.tout - out0
        row["cost_usd"] = row["tokens_in"] * PRICE_IN / 1e6 + row["tokens_out"] * PRICE_OUT / 1e6
        rows.append(row)
        print(f"{c.claim_id:9} {row['decision']:12} {'ok ' if row['decision_ok'] else 'WRONG'} {row['seconds']}s")

    # Without --tag this overwrites the committed Step 7 files; with --tag it writes only under eval/results/.
    results_path = Path(f"eval/results/regression_{tag}.json") if tag else Path("eval/results.json")
    results_path.write_text(json.dumps(rows, indent=1) + "\n")
    write_report(rows, Path(f"eval/results/regression_{tag}.md") if tag else Path("docs/eval-report.md"))


def pct(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else float("nan")


def write_report(rows, out_path: Path = Path("docs/eval-report.md")):
    n = len(rows)
    ext = pct([h for r in rows for h in r["field_hits"].values()])
    dec = pct([r["decision_ok"] for r in rows])
    cite = pct([r["has_citation"] for r in rows])
    secs = [r["seconds"] for r in rows]
    cost = [r["cost_usd"] for r in rows]
    avg_s, p95 = statistics.mean(secs), sorted(secs)[int(0.95 * (n - 1))]
    avg_c = statistics.mean(cost)

    def ok(flag):
        return "PASS" if flag else "FAIL"

    L = [f"# ClaimFlow AI: Evaluation report", "",
         f"Run: {datetime.now():%Y-%m-%d %H:%M} | model: `{settings.model_name}` | claims: {n} "
         f"(synthetic, labelled) | one run (LLM output can vary between runs)", "",
         "## Results against PRD targets", "",
         "| Metric | Result | Target | |", "|---|---|---|---|",
         f"| Field extraction accuracy | {ext:.1%} | ≥ {TARGETS['extraction']:.0%} | {ok(ext >= TARGETS['extraction'])} |",
         f"| Decision accuracy | {dec:.1%} | ≥ {TARGETS['decision']:.0%} | {ok(dec >= TARGETS['decision'])} |",
         f"| Decisions with ≥1 policy citation (excl. needs_info) | {cite:.1%} | {TARGETS['citation']:.0%} | {ok(cite >= TARGETS['citation'])} |",
         f"| Latency per claim (avg / p95) | {avg_s:.1f}s / {p95:.1f}s | < {TARGETS['latency_s']:.0f}s | {ok(p95 < TARGETS['latency_s'])} |",
         f"| Cost per claim (avg) | ${avg_c:.4f} | < ${TARGETS['cost_usd']:.2f} | {ok(avg_c < TARGETS['cost_usd'])} |", "",
         f"Cost uses ${PRICE_IN:.2f} / ${PRICE_OUT:.2f} per million input/output tokens. "
         f"Average {statistics.mean(r['tokens_in'] for r in rows):.0f} tokens in, "
         f"{statistics.mean(r['tokens_out'] for r in rows):.0f} out per claim; total ${sum(cost):.3f}.", "",
         "## By category", "", "| Category | Claims | Decision acc. | Extraction acc. | Flags exact |", "|---|---|---|---|---|"]
    by = defaultdict(list)
    for r in rows:
        by[r["category"]].append(r)
    for cat, rs in by.items():
        L.append(f"| {cat} | {len(rs)} | {pct([r['decision_ok'] for r in rs]):.0%} | "
                 f"{pct([h for r in rs for h in r['field_hits'].values()]):.0%} | "
                 f"{pct([r['flags_ok'] for r in rs]):.0%} |")
    rec = pct([r.get("retrieval_recall") for r in rows])
    ecc = pct([r.get("expected_clause_cited") for r in rows])
    L += ["", "## Retrieval and citations", "",
          f"- Retrieval recall (coverage + exclusions context, rule clauses excluded): {rec:.0%}",
          f"- Expected clause cited by the assessor (any): {ecc:.0%}", "",
          "## Failures", ""]
    bad = [r for r in rows if not r["decision_ok"]]
    L.append("**Wrong decisions:** none" if not bad else "**Wrong decisions:**")
    for r in bad:
        L.append(f"- `{r['claim_id']}` ({r['category']}): expected `{r['expected_decision']}`, got "
                 f"`{r['decision']}`. {r.get('reasoning', r.get('error', ''))[:220]}")
    miss = [(r["claim_id"], f, v) for r in rows for f, v in r["field_misses"].items()]
    L.append("")
    L.append("**Extraction misses:** none" if not miss else "**Extraction misses:**")
    for cid, f, (want, got) in miss:
        L.append(f"- `{cid}` `{f}`: expected `{want}`, got `{got}`")
    L += ["", "## How to read this", "",
          "- Data is synthetic and written by the author. Categories `covered`, `not_covered`, `partial` and "
          "`edge` are clean cases. Category `hard` adds typos, OCR noise, boundaries and ambiguity.",
          "- One run only. Re-run `python -m eval.run_all` to check stability.",
          "- Rules (expired policy, missing data, late report) never call the LLM, so those claims cost nothing.", ""]
    out_path.write_text("\n".join(L))
    print("\n".join(L[:20]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", help="write results to eval/results/regression_<tag>.* instead of the tracked files")
    main(ap.parse_args().tag)
