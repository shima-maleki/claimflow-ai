"""Runtime protection (fails closed) against the orjson memory-safety advisories. Loaded automatically at interpreter start.

The Docker image puts this folder on PYTHONPATH, and Python imports `sitecustomize` before any application code. It replaces
`orjson.dumps` and `orjson.loads` with functions that raise instead of running the vulnerable native code. ClaimFlow never calls
orjson (see docs/security-and-scalability.md), so nothing changes in normal operation; if some future code path or dependency
does reach it, the request fails loudly (and `BLOCKED` is written to stderr, never any data) instead of being exploitable.

Set ALLOW_ORJSON=1 to switch the guard off (for example after upgrading to a fixed orjson release).
Every package that imports orjson does `import orjson` and calls `orjson.dumps(...)`, so replacing the attributes covers all of them.
"""
import os
import sys


def _install() -> None:
    if os.environ.get("ALLOW_ORJSON") == "1":
        return
    try:
        import orjson
    except ImportError:
        return

    def blocked(name):
        def refuse(*args, **kwargs):
            sys.stderr.write(f"BLOCKED: orjson.{name} is disabled in this deployment (unfixed advisories; ALLOW_ORJSON=1 to allow)\n")
            raise RuntimeError(f"orjson.{name} is disabled in this deployment")
        refuse.__name__ = name
        return refuse

    orjson.dumps = blocked("dumps")
    orjson.loads = blocked("loads")


_install()
