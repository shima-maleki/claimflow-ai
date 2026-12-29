"""Full evaluation: runs labelled claims through the real pipeline (PAID: it calls the model).

  python -m eval.run_all --run-id current-001 --budget-usd 2 [--split claims|dev|heldout]
                         [--dataset-version v1|v2] [--confirm-heldout] [--max-claims N] [--allow-dirty]

Results go ONLY to eval/results_current/<run-id>/ (see eval/runstore.py). Historical results, the Step 7
report and the original datasets are protected and cannot be written by this script.
A budget is required; the run stops, and says so, when the next call could exceed it.
"""
import argparse
import hashlib
import json
import sys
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
from eval import metrics as M
from eval.citation_metrics import compute as citation_compute
from eval.dataset import OVERLAY, contested_ids, load_claims, split_files
from eval.runstore import (create_run, dataset_fingerprint, environment, git_state, now, seal,
                           write_json)
from eval.safeguards import BudgetExceeded, SpendGuard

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


def main(run_id: str, budget_usd: float, split: str = "claims", version: str = "v1",
         confirm_heldout: bool = False, max_claims: int | None = None, allow_dirty: bool = False,
         max_calls: int | None = None):
    if split == "heldout" and not confirm_heldout:
        sys.exit("The held-out split is for one deliberate evaluation. Add --confirm-heldout to use it.")
    git = git_state()
    if git["dirty"] and not allow_dirty:
        sys.exit("The working tree has uncommitted changes, so the run could not be reproduced from its commit. "
                 "Commit first, or pass --allow-dirty (it is recorded in the metadata).")
    claims, applied = load_claims(split, version)
    contested = contested_ids(split, version)  # fixed in the dataset overlay before the run
    claims = claims[:max_claims] if max_claims else claims
    run_dir = create_run(run_id)  # refuses a reused id and any protected path
    started = now()
    col, register = build_index(chromadb.EphemeralClient()), load_register()
    client = SpendGuard(get_client(), budget_usd, PRICE_IN, PRICE_OUT, max_calls)
    rows, aborted = [], None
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
            if client.tripped:  # the spending guard refused: stop, do not record a fake failure
                aborted = str(e) if isinstance(e, BudgetExceeded) else "budget guard tripped"
                print(f"STOPPED by the spending guard at {c.claim_id}: {aborted}")
                break
            row.update(decision="ERROR", decision_ok=False, error=getattr(e, "kind", type(e).__name__),
                       error_code=getattr(e, "code", None), flags_ok=False,
                       field_hits={f: False for f in FIELDS}, field_misses={})
        row["seconds"] = round(time.perf_counter() - t, 2)
        row["tokens_in"], row["tokens_out"] = client.tin - in0, client.tout - out0
        row["cost_usd"] = row["tokens_in"] * PRICE_IN / 1e6 + row["tokens_out"] * PRICE_OUT / 1e6
        rows.append(row)
        print(f"{c.claim_id:9} {row['decision']:12} {'ok ' if row['decision_ok'] else 'WRONG'} "
              f"{row['seconds']}s  spent ${client.cost:.4f}/{budget_usd}")

    meta = {"run_id": run_id, "started": started, "finished": now(), "command": " ".join(sys.argv),
            "git": git, "environment": environment(), "model": settings.model_name,
            "prices_usd_per_million": {"input": PRICE_IN, "output": PRICE_OUT},
            "budget_usd": budget_usd, "spent_usd": round(client.cost, 6), "calls": client.calls,
            "aborted_by_guard": aborted, "claims_planned": len(claims), "claims_run": len(rows),
            "dataset": {"split": split, "version": version, "files": len(split_files(split)),
                        "fingerprint_sha256": dataset_fingerprint(split_files(split)),
                        "label_corrections_applied": applied, "contested_ids": contested,
                        "overlay_sha256": (hashlib.sha256(OVERLAY.read_bytes()).hexdigest() if version == "v2" and OVERLAY.exists() else None)},
            "heldout_used": split == "heldout",
            "note": "Sequential run. Output varies between runs; one run is not a stable estimate."}
    write_json(run_dir / "results.json", rows)
    gold = {c.claim_id: c for c in claims}
    if rows:
        write_report(rows, run_dir / "report.md", extra=extra_sections(rows, gold, register, meta))
    else:
        (run_dir / "report.md").write_text("# No claims were evaluated\n\n" + f"Stopped: {aborted}\n")
    write_json(run_dir / "metadata.json", meta)
    seal(run_dir)
    print(f"\nSealed: {run_dir}  (spent ${client.cost:.4f} of ${budget_usd})")


def extra_sections(rows, gold, register, meta):
    """Sections added to the report: error analysis, reliability and the citation / faithfulness split."""
    from app.rag.policy_index import clause_citations
    acc, unsafe, rel = M.accuracy(rows), M.unsafe_covered(rows), M.reliability(rows)
    split_acc = M.accuracy_split(rows, meta["dataset"].get("contested_ids", []))
    labels = list(M.LABELS) + [M.FAILED]
    cm = M.confusion_matrix(rows)
    def line(name, a):
        if not a["n"]:
            return f"| {name} | 0 | n/a | n/a |"
        lo, hi = a["ci95"]
        return f"| {name} | {a['correct']} / {a['n']} | {a['accuracy']:.1%} | {lo:.1%} to {hi:.1%} |"
    c_ids = split_acc["contested_ids"]
    L = ["", "## Decision accuracy, with explicit denominators", "",
         "| Set | Correct / claims | Accuracy | 95% Wilson interval |", "|---|---|---|---|",
         line("All claims (headline, includes contested)", split_acc["all"]),
         line("Excluding contested claims", split_acc["excluding_contested"]),
         line("Contested claims only", split_acc["contested"]), "",
         f"Contested claims ({len(c_ids)}): {', '.join(c_ids) if c_ids else 'none in this dataset version'}. The list is fixed in "
         "`data/eval_v2/label_overlay.json` before any run and is never chosen from results; contested claims keep their original label "
         "(or the approved v2 label) and are reported on their own line, not dropped. A technical failure counts as wrong. "
         "One run: the interval does not include run-to-run variation.", "",
         "## Confusion matrix (rows: expected, columns: got)", "",
         "| expected \\ got | " + " | ".join(labels) + " |", "|---|" + "---|" * len(labels)]
    for e in M.LABELS:
        L.append(f"| {e} | " + " | ".join(str(cm.get(e, {}).get(g, 0)) for g in labels) + " |")
    L += ["", "## Unsafe `covered`", "",
          f"`covered` where the label is not `covered`: **{unsafe['count']} of {unsafe['at_risk']}** at-risk claims"
          + (f" ({unsafe['rate']:.1%}); by label {unsafe['by_expected']}; claims {unsafe['claim_ids']}" if unsafe["count"] else "") + ".", "",
          "## Pipeline reliability", "",
          f"- Technical failures: {rel['technical_failures']}/{rel['claims']}"
          + (f" by kind {rel['failures_by_kind']}" if rel["technical_failures"] else ""),
          f"- Answered by: {rel['answered_by']}",
          f"- Fallback rate (failed the deterministic checks twice): "
          + ("n/a" if rel["fallback_rate"] is None else f"{rel['fallback_rate']:.1%}"),
          f"- Decided by the rules alone: " + ("n/a" if rel["rules_rate"] is None else f"{rel['rules_rate']:.1%}"), ""]
    items = [(r["claim_id"], r["decision"], r["cited"], (r["assessment"].get("source") == "rules"))
             for r in rows if r.get("assessment")]
    cit = citation_compute(items, gold, register, clause_citations())
    f = lambda v: "n/a" if v is None else f"{v:.0%}"
    L += ["## Citation correctness (deterministic) is NOT faithfulness", "",
          f"Presence {f(cit['presence'])}, validity {f(cit['validity'])}, right clause role {f(cit['roles'])}, "
          f"answer-key recall {f(cit['recall'])}, precision {f(cit['precision'])} (precision understates: the key lists only decisive clauses). "
          "These check that a cited clause exists and is the right kind. They do **not** show that the cited text supports the conclusion.", "",
          "## Faithfulness", "",
          "**Not measured in this run.** Faithfulness (does the cited text support the reasoning?) needs a judge and a "
          "human-validated sample: see `python -m eval.faithfulness`.", "",
          "## Run metadata", "",
          f"Commit `{meta['git']['commit'][:10]}` (dirty: {meta['git']['dirty']}), model `{meta['model']}`, "
          f"dataset {meta['dataset']['split']}/{meta['dataset']['version']} "
          f"(sha256 {meta['dataset']['fingerprint_sha256'][:12]}), spent ${meta['spent_usd']} of ${meta['budget_usd']}"
          + (f", **stopped by the spending guard: {meta['aborted_by_guard']}**" if meta["aborted_by_guard"] else "") + ".", ""]
    return L


def pct(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else float("nan")


def write_report(rows, out_path: Path, extra=None):
    from eval.safeguards import assert_writable
    assert_writable(out_path)  # first: never compute into a protected path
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
    out_path.write_text("\n".join(L + (extra or [])))
    print("\n".join(L[:20]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="PAID evaluation run. Results are written to eval/results_current/<run-id>/ only.")
    ap.add_argument("--run-id", required=True, help="unique id, for example current-001; an id cannot be reused")
    ap.add_argument("--budget-usd", type=float, required=True, help="hard spending limit; the run stops before exceeding it")
    ap.add_argument("--split", choices=["claims", "dev", "heldout"], default="claims")
    ap.add_argument("--dataset-version", choices=["v1", "v2"], default="v1")
    ap.add_argument("--confirm-heldout", action="store_true")
    ap.add_argument("--max-claims", type=int, help="for a small dry run, for example 3")
    ap.add_argument("--max-calls", type=int)
    ap.add_argument("--allow-dirty", action="store_true")
    a = ap.parse_args()
    main(a.run_id, a.budget_usd, a.split, a.dataset_version, a.confirm_heldout, a.max_claims, a.allow_dirty, a.max_calls)
