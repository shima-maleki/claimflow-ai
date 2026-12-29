"""One immutable directory per evaluation run, with the facts needed to reproduce it.

    eval/results_current/<run-id>/
        results.json   rows, one per claim
        report.md      generated report
        metadata.json  commit, dataset checksum, model, prices, budget, command, timings, versions
        CHECKSUMS.sha256

A run id can be used once. `seal` writes the checksums and makes the files read-only;
`python -m eval.runstore` re-checks every run. Historical results in eval/results/ are never touched.
"""
import hashlib
import json
import platform
import re
import subprocess
import sys
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from eval.safeguards import ROOT, assert_writable

RUNS = ROOT / "eval" / "results_current"
RUN_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{2,60}$")


def _git(*args) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True).stdout.strip()


def git_state() -> dict:
    status = _git("status", "--porcelain")
    return {"commit": _git("rev-parse", "HEAD"), "branch": _git("branch", "--show-current"), "dirty": bool(status)}


def dataset_fingerprint(paths) -> str:
    h = hashlib.sha256()
    for p in sorted(Path(x) for x in paths):
        h.update(p.name.encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def environment() -> dict:
    def v(name):
        try:
            return version(name)
        except PackageNotFoundError:
            return None
    return {"python": sys.version.split()[0], "platform": platform.platform(),
            "packages": {n: v(n) for n in ("anthropic", "chromadb", "pydantic", "langgraph", "fastapi")}}


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def create_run(run_id: str, root: Path = RUNS) -> Path:
    if not RUN_ID.match(run_id):
        raise ValueError("run id: 3-61 chars of a-z 0-9 . _ - , starting with a letter or digit")
    path = root / run_id
    assert_writable(path)
    path.mkdir(parents=True, exist_ok=False)  # a run id is used once, never overwritten
    return path


def seal(path: Path) -> None:
    files = sorted(f for f in path.iterdir() if f.name != "CHECKSUMS.sha256")
    lines = [f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.name}" for f in files]
    (path / "CHECKSUMS.sha256").write_text("\n".join(lines) + "\n")
    for f in path.iterdir():
        f.chmod(0o444)


def verify_run(path: Path) -> list[str]:
    sums = path / "CHECKSUMS.sha256"
    if not sums.exists():
        return [f"{path.name}: not sealed (no CHECKSUMS.sha256)"]
    recorded = dict(reversed(l.split("  ", 1)) for l in sums.read_text().splitlines() if l)
    problems = []
    for name, digest in recorded.items():
        f = path / name
        if not f.exists():
            problems.append(f"{path.name}/{name}: missing")
        elif hashlib.sha256(f.read_bytes()).hexdigest() != digest:
            problems.append(f"{path.name}/{name}: modified after it was sealed")
    problems += [f"{path.name}/{f.name}: not in the checksums" for f in path.iterdir()
                 if f.name not in recorded and f.name != "CHECKSUMS.sha256"]
    return problems


def verify_all(root: Path = RUNS) -> list[str]:
    return [p for d in sorted(root.iterdir()) if d.is_dir() for p in verify_run(d)] if root.exists() else []


def write_json(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, indent=1, default=str) + "\n")


if __name__ == "__main__":
    problems = verify_all()
    print("\n".join(problems) or f"OK: {len(list(RUNS.glob('*/'))) if RUNS.exists() else 0} sealed run(s) intact")
    sys.exit(1 if problems else 0)
