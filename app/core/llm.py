"""Shared Claude tool-call helper.

Failure handling, by layer:
- Transient API errors (timeouts, 429, 5xx, network): the Anthropic SDK retries these itself with
  exponential backoff + jitter and honours Retry-After. We do NOT retry them again; when the SDK
  gives up we classify the error (see errors.translate) so the claim can be retried later.
- Invalid structured output or a missing tool call: retried here, bounded, by telling the model
  what was wrong. If still invalid we raise PipelineError("invalid_output").
"""
import logging

import anthropic
from pydantic import ValidationError

from app.core.config import settings
from app.core.errors import PipelineError, translate
from app.core.log import log_event


def get_client() -> anthropic.Anthropic:
    # The SDK default read timeout is 10 minutes: far too long for an interactive review tool.
    return anthropic.Anthropic(api_key=settings.anthropic_api_key,
                               max_retries=settings.llm_max_retries,
                               timeout=settings.llm_timeout_s)


class OutputRejected(ValueError):
    """A parse step rejected the model's output. `code` is a fixed, log-safe reason; the message
    (which may echo model or claim text) goes back to the model only, never to logs."""

    def __init__(self, code: str, message: str, issues: list[str] | None = None):
        super().__init__(message)
        self.code = code
        self.issues = issues or []  # fixed check codes, safe to log


def _safe_reason(e: ValueError) -> str:
    """Why an output was rejected, without echoing any value (they may contain claim text)."""
    if isinstance(e, ValidationError):
        return "validation_error fields=" + ",".join(".".join(map(str, x["loc"])) for x in e.errors())
    if isinstance(e, OutputRejected):
        return e.code + (":" + ",".join(e.issues) if e.issues else "")
    return type(e).__name__


def call_tool(client, system: str, user: str, tool: dict, parse, max_attempts: int = 2, max_tokens: int = 2048):
    """Ask Claude to call `tool`; run `parse(tool_input)`; on bad output retry (bounded)."""
    messages = [{"role": "user", "content": user}]
    reason, code = "no attempt made", None
    for attempt in range(1, max_attempts + 1):
        try:
            resp = client.messages.create(
                model=settings.model_name, max_tokens=max_tokens, system=system,
                tools=[tool], tool_choice={"type": "auto"}, messages=messages)
        except anthropic.APIError as e:  # the SDK has already retried what could be retried
            raise translate(e) from e
        block = next((b for b in resp.content if b.type == "tool_use"), None)
        if block is None:  # answered in prose instead of calling the tool
            reason, code = "no_tool_call", "no_tool_call"
            messages += [{"role": "assistant", "content": resp.content},
                         {"role": "user", "content": f"Call the {tool['name']} tool."}]
        else:
            try:
                return parse(block.input)
            except ValueError as e:  # pydantic ValidationError is a ValueError
                reason = _safe_reason(e)
                code = e.code if isinstance(e, OutputRejected) else "validation_error"
                messages += [{"role": "assistant", "content": resp.content},
                             {"role": "user", "content": [{
                                 "type": "tool_result", "tool_use_id": block.id, "is_error": True,
                                 "content": f"Invalid output, fix and call the tool again: {e}"}]}]
        log_event("llm_output_rejected", logging.WARNING, tool=tool["name"], attempt=attempt,
                  max_attempts=max_attempts, reason=reason)
    raise PipelineError("invalid_output", True, f"{tool['name']}: {reason}", code=code)
