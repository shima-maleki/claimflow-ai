"""Shared Claude tool-call helper: call, validate, retry with the error."""
import anthropic

from app.core.config import settings


def get_client() -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=settings.anthropic_api_key)


def call_tool(client, system: str, user: str, tool: dict, parse, max_attempts: int = 2):
    """Ask Claude to call `tool`; run `parse(tool_input)`; on ValueError retry once with the error."""
    messages = [{"role": "user", "content": user}]
    last_error = None
    for _ in range(max_attempts):
        resp = client.messages.create(
            model=settings.model_name, max_tokens=1024, system=system,
            tools=[tool], tool_choice={"type": "auto"}, messages=messages)
        block = next((b for b in resp.content if b.type == "tool_use"), None)
        if block is None:  # answered in prose instead of calling the tool
            last_error = ValueError(f"model did not call {tool['name']}")
            messages += [{"role": "assistant", "content": resp.content},
                         {"role": "user", "content": f"Call the {tool['name']} tool."}]
            continue
        try:
            return parse(block.input)
        except ValueError as e:  # pydantic ValidationError is a ValueError
            last_error = e
            messages += [{"role": "assistant", "content": resp.content},
                         {"role": "user", "content": [{
                             "type": "tool_result", "tool_use_id": block.id, "is_error": True,
                             "content": f"Invalid output, fix and call the tool again: {e}"}]}]
    raise last_error
