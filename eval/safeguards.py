"""Protection for the historical results and a hard spending limit for paid runs. No API calls here.

* `assert_writable(path)` refuses to write into the historical results, the original datasets or the
  committed Step 7 files. `python -m eval.safeguards` checks they are byte-for-byte unchanged against
  `eval/historical_checksums.json`.
* `SpendGuard` wraps an Anthropic client, counts tokens, and refuses a call that could push the run
  past its budget. The budget is REQUIRED: there is no default.
"""
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECKSUMS = ROOT / "eval" / "historical_checksums.json"
# Everything here is read-only for new work. New results go to eval/results_current/<run-id>/.
PROTECTED = ["eval/results", "eval/results.json", "docs/eval-report.md",
             "data/claims", "data/eval", "data/policies", "data/policy_register.json"]


def _inside(path: Path, folder: Path) -> bool:
    return path == folder or folder in path.parents


def assert_writable(path) -> Path:
    p = Path(path).resolve()
    for name in PROTECTED:
        if _inside(p, (ROOT / name).resolve()):
            raise PermissionError(f"{path} is protected historical data ({name}); write under eval/results_current/")
    return p


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def protected_files() -> list[Path]:
    files = []
    for name in PROTECTED:
        p = ROOT / name
        files += [p] if p.is_file() else sorted(f for f in p.rglob("*") if f.is_file() and "__pycache__" not in f.parts)
    return [f for f in files if f.name != ".DS_Store"]


def snapshot() -> dict[str, str]:
    return {str(f.relative_to(ROOT)): sha256(f) for f in protected_files()}


def verify_historical() -> list[str]:
    """Problems found (empty = every protected file is exactly as recorded)."""
    recorded = json.loads(CHECKSUMS.read_text())["files"]
    now = snapshot()
    out = [f"modified: {k}" for k in recorded if k in now and now[k] != recorded[k]]
    out += [f"missing: {k}" for k in recorded if k not in now]
    out += [f"unrecorded new file: {k}" for k in now if k not in recorded]
    return out


class BudgetExceeded(RuntimeError):
    pass


class SpendGuard:
    """Counts tokens and cost; refuses a call whose worst case would exceed the budget.

    Worst case = estimated input (characters / 3, deliberately high) + the full `max_tokens` output.
    `tripped` is set when it refuses, so a runner can stop instead of recording the refusal as a failure.
    Not covered: SDK-internal retries of a failed request (failed requests are mostly not billed).
    """

    def __init__(self, inner, budget_usd: float, price_in: float, price_out: float, max_calls: int | None = None):
        if not budget_usd or budget_usd <= 0:
            raise ValueError("a positive budget_usd is required")
        self.inner, self.budget, self.max_calls = inner, budget_usd, max_calls
        self.price_in, self.price_out = price_in, price_out
        self.tin = self.tout = self.calls = 0
        self.tripped = False
        self.messages = self

    @property
    def cost(self) -> float:
        return self.tin * self.price_in / 1e6 + self.tout * self.price_out / 1e6

    def _worst_case(self, kw) -> float:
        est_in = len(json.dumps([kw.get("system"), kw.get("messages"), kw.get("tools")], default=str)) / 3
        return est_in * self.price_in / 1e6 + kw.get("max_tokens", 4096) * self.price_out / 1e6

    def create(self, **kw):
        if self.max_calls is not None and self.calls >= self.max_calls:
            self.tripped = True
            raise BudgetExceeded(f"call limit {self.max_calls} reached")
        if self.cost + self._worst_case(kw) > self.budget:
            self.tripped = True
            raise BudgetExceeded(f"budget ${self.budget:.2f} would be exceeded (spent ${self.cost:.4f})")
        r = self.inner.messages.create(**kw)
        self.calls += 1
        self.tin += r.usage.input_tokens
        self.tout += r.usage.output_tokens
        return r


if __name__ == "__main__":
    if "--write" in sys.argv:  # only for creating the file the first time
        CHECKSUMS.write_text(json.dumps({"note": "SHA-256 of every protected historical file. Do not regenerate to hide a change.",
                                         "files": snapshot()}, indent=1) + "\n")
        print("wrote", CHECKSUMS)
    else:
        problems = verify_historical()
        print("\n".join(problems) or f"OK: {len(snapshot())} protected files unchanged")
        sys.exit(1 if problems else 0)
