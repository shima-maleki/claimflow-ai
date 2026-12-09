"""Unit tests with a fake Claude client (no API calls, no cost)."""
from types import SimpleNamespace

from app.agents.extract import extract_claim


def fake_client(*payloads):
    calls = iter(payloads)

    def create(**kw):
        block = SimpleNamespace(type="tool_use", id="t1", input=next(calls))
        return SimpleNamespace(content=[block])

    return SimpleNamespace(messages=SimpleNamespace(create=create))


def test_valid_output_is_returned():
    c = extract_claim("x", fake_client({"policy_number": "CMP-1", "claimed_amount": 10}))
    assert c.policy_number == "CMP-1" and c.claimed_amount == 10


def test_retries_once_on_invalid_output():
    bad = {"claimed_amount": -5}  # violates ge=0
    good = {"claimed_amount": 5}
    assert extract_claim("x", fake_client(bad, good)).claimed_amount == 5
