"""Suite-wide tripwires for two dependency advisories that are NOT reachable today.

The audited advisories for `orjson` (memory-safety bugs in orjson.dumps / orjson.loads) and for the Chroma SERVER do not apply while
this application (a) never calls orjson and (b) uses Chroma only embedded. Instead of trusting that forever, the suite records every orjson call
and every import of Chroma's server module, and FAILS the run if either happens. If you see this failure: the assumption in
docs/security-and-scalability.md no longer holds, so re-assess the advisory before you merge.
"""
import os
import sys

try:
    import orjson
except ImportError:  # orjson is optional for the tripwire
    orjson = None

ORJSON_CALLS: list[tuple[str, str, str]] = []


def _wrap(name, fn):
    def inner(*a, **k):
        f = sys._getframe(1)
        ORJSON_CALLS.append((name, os.path.relpath(f.f_code.co_filename) if f.f_code.co_filename.startswith(os.getcwd()) else f.f_code.co_filename.split("site-packages/")[-1], f.f_code.co_name))
        return fn(*a, **k)
    return inner


if orjson is not None:
    orjson.dumps, orjson.loads = _wrap("dumps", orjson.dumps), _wrap("loads", orjson.loads)


def unexpected_dependency_use() -> list[str]:
    """Anything that would invalidate the 'advisory is not reachable' assessment."""
    problems = [f"orjson.{n} called from {where}:{fn}" for n, where, fn in ORJSON_CALLS]
    problems += [f"Chroma server module imported: {m}" for m in sorted(sys.modules) if m.startswith("chromadb.server")]
    return problems


def pytest_sessionfinish(session, exitstatus):
    problems = [] if os.environ.get("ALLOW_ADVISORY_PATHS") else unexpected_dependency_use()
    if problems:
        print("\n\nDEPENDENCY TRIPWIRE (see tests/conftest.py):\n  " + "\n  ".join(problems[:10]))
        session.exitstatus = 1
