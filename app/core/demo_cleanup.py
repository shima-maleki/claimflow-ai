"""Scheduled deletion of old claims in a public demo (off unless DEMO_TTL_MINUTES is set)."""
import logging
import threading
from datetime import datetime, timedelta, timezone

from app.core.log import log_event


def started_at(graph, claim_id: str) -> datetime | None:
    """When the claim's first checkpoint was written (the list is newest first)."""
    oldest = None
    for tup in graph.checkpointer.list({"configurable": {"thread_id": claim_id}}):
        oldest = tup
    return datetime.fromisoformat(oldest.checkpoint["ts"]) if oldest else None


def purge_expired(graph, ttl: timedelta, active: set[str], lock_for, now: datetime | None = None) -> list[str]:
    """Delete every claim older than `ttl` (never one being processed right now). Returns the ids removed."""
    now = now or datetime.now(timezone.utc)
    ids, removed = [], []
    for tup in graph.checkpointer.list(None):
        tid = tup.config["configurable"]["thread_id"]
        if tid not in ids:
            ids.append(tid)
    for tid in ids:
        if tid in active:
            continue
        t0 = started_at(graph, tid)
        if t0 and now - t0 >= ttl:
            with lock_for(tid):  # do not delete under a decision that is being recorded
                graph.checkpointer.delete_thread(tid)
            removed.append(tid)
    return removed


def start(graph, ttl_minutes: int, interval_s: int, active, lock_for, stop: threading.Event) -> threading.Thread:
    def loop():
        while not stop.wait(interval_s):
            try:
                n = len(purge_expired(graph, timedelta(minutes=ttl_minutes), set(active), lock_for))
                if n:
                    log_event("demo_cleanup", logging.INFO, removed=n)  # a count only, never an id
            except Exception as e:  # keep cleaning on the next tick
                log_event("demo_cleanup_error", logging.ERROR, exception=type(e).__name__)
    t = threading.Thread(target=loop, name="demo-cleanup", daemon=True)
    t.start()
    return t
