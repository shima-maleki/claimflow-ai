"""Explicit error taxonomy. A technical failure is never an insurance decision:
it ends up as a `failure` on the claim, never as a Decision or an Assessment."""
import sqlite3

import anthropic
from chromadb.errors import ChromaError

# Safe, user-facing text per failure kind. Raw exception text stays in the logs only.
USER_MESSAGES = {
    "llm_timeout": "The AI service timed out.",
    "llm_network": "The AI service could not be reached.",
    "llm_rate_limited": "The AI service is rate limiting requests.",
    "llm_unavailable": "The AI service is temporarily unavailable.",
    "llm_auth": "The AI service rejected our credentials (configuration problem).",
    "llm_request_rejected": "The AI service rejected the request.",
    "invalid_output": "The AI returned output that failed validation, even after retries.",
    "retrieval_failed": "Policy retrieval failed.",
    "storage_error": "The database is temporarily unavailable.",
    "interrupted": "Processing was interrupted (for example a server restart).",
    "internal_error": "An unexpected internal error occurred.",
}


class PipelineError(Exception):
    """A classified technical failure. `retryable` is a hint: could trying again help?"""

    def __init__(self, kind: str, retryable: bool, detail: str = "", code: str | None = None):
        super().__init__(f"{kind}: {detail}" if detail else kind)
        self.kind, self.retryable, self.detail = kind, retryable, detail
        self.code = code  # fixed reason code of the last rejected output, e.g. "verification_failed"


class StepFailure(Exception):
    """A workflow step failed. Raised by the graph; the API records it on the claim."""

    def __init__(self, step: str, error: PipelineError, ms: int):
        super().__init__(f"{step}: {error}")
        self.step, self.error, self.ms = step, error, ms


def translate(exc: BaseException) -> PipelineError:
    """Map any exception to a PipelineError. Order matters: subclasses first."""
    if isinstance(exc, PipelineError):
        return exc
    name = type(exc).__name__
    if isinstance(exc, anthropic.APITimeoutError):
        return PipelineError("llm_timeout", True, name)
    if isinstance(exc, anthropic.APIConnectionError):
        return PipelineError("llm_network", True, name)
    if isinstance(exc, anthropic.RateLimitError):
        return PipelineError("llm_rate_limited", True, name)
    if isinstance(exc, anthropic.InternalServerError):  # every 5xx, including 529 overloaded
        return PipelineError("llm_unavailable", True, name)
    if isinstance(exc, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
        return PipelineError("llm_auth", False, name)
    if isinstance(exc, anthropic.APIStatusError):  # 400, 404, 409, 422 ...: our request is wrong
        return PipelineError("llm_request_rejected", False, name)
    if isinstance(exc, sqlite3.Error):
        return PipelineError("storage_error", True, name)
    if isinstance(exc, ChromaError):
        return PipelineError("retrieval_failed", True, name)
    return PipelineError("internal_error", False, name)
