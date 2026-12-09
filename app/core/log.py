"""Structured (JSON) logging. Events carry the claim id, never claim content."""
import contextvars
import json
import logging
import sys

claim_id_var: contextvars.ContextVar = contextvars.ContextVar("claim_id", default=None)
logger = logging.getLogger("claimflow")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data = {"ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"), "level": record.levelname,
                "event": record.getMessage(), **getattr(record, "fields", {})}
        return json.dumps(data, default=str)


def configure_logging() -> None:
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False


def log_event(event: str, level: int = logging.INFO, **fields) -> None:
    """Fields must be metadata only (ids, step names, error kinds, counts, timings)."""
    logger.log(level, event, extra={"fields": {"claim_id": claim_id_var.get(), **fields}})
