"""The demo's compose and Fly.io configuration, checked as data. Nothing is deployed or contacted."""
import os
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def compose():
    return yaml.safe_load((ROOT / "docker-compose.demo.yml").read_text())["services"]


@pytest.fixture(scope="module")
def api():
    return tomllib.loads((ROOT / "fly.api.toml").read_text())


@pytest.fixture(scope="module")
def ui():
    return tomllib.loads((ROOT / "fly.ui.toml").read_text())


SAFEGUARDS = ["SESSION_ISOLATION", "MAX_CLAIM_CHARS", "MAX_REQUEST_BYTES", "MAX_CLAIMS_PER_SESSION", "MAX_TOTAL_CLAIMS",
              "RATE_LIMIT_REQUESTS_PER_MINUTE", "RATE_LIMIT_WRITES_PER_MINUTE", "RATE_LIMIT_GLOBAL_WRITES_PER_MINUTE", "DEMO_TTL_MINUTES"]


def test_the_compose_backend_is_private(compose):
    assert "ports" not in compose["api"] and compose["api"]["expose"] == ["8000"]  # nothing published to the host
    assert compose["ui"]["ports"] == ["8501:8501"]  # only the UI is reachable
    assert compose["ui"]["environment"]["API_URL"] == "http://api:8000"


def test_the_compose_demo_turns_on_rate_limits_and_cleanup(compose):
    env = compose["api"]["environment"]
    for key in SAFEGUARDS:
        assert int(env[key]) > 0, key
    assert int(env["RATE_LIMIT_WRITES_PER_MINUTE"]) < int(env["RATE_LIMIT_REQUESTS_PER_MINUTE"])


# ---------------- Fly.io ----------------

def test_the_fly_api_has_no_public_service(api):
    assert "http_service" not in api and "services" not in api  # no public address, only the private network
    assert api["app"] != tomllib.loads((ROOT / "fly.ui.toml").read_text())["app"]
    assert "smoke_server.py" in api["processes"]["app"]  # the scripted model, never the real one
    assert api["env"]["SMOKE_HOST"] == "::"  # Fly's private network is IPv6


def test_the_fly_ui_is_the_only_public_service(ui):
    svc = ui["http_service"]
    assert svc["internal_port"] == 8501 and svc["force_https"] is True
    assert svc["auto_stop_machines"] == "stop" and svc["min_machines_running"] == 0
    assert svc["concurrency"]["hard_limit"] >= svc["concurrency"]["soft_limit"] > 0
    assert svc["checks"][0]["path"] == "/_stcore/health"


def test_the_fly_ui_reaches_the_api_over_the_private_network(api, ui):
    assert ui["env"]["API_URL"] == f"http://{api['app']}.internal:8000"
    assert api["processes"]["app"].endswith(" 8000")


def test_both_fly_apps_are_small_and_hold_no_secrets(api, ui):
    for cfg in (api, ui):
        assert cfg["vm"][0]["memory"] == "512mb" and cfg["vm"][0]["size"] == "shared-cpu-1x"
        assert not any("ANTHROPIC" in k.upper() or "KEY" in k.upper() or "SECRET" in k.upper() for k in cfg["env"])
        assert "mounts" not in cfg  # state is not on a volume: a root-owned volume would not be writable by uid 10001


def test_fly_and_compose_use_the_same_safeguards_and_banner(compose, api, ui):
    for key in SAFEGUARDS:
        assert api["env"][key] == compose["api"]["environment"][key], key
    assert ui["env"]["DEMO_BANNER"] == compose["ui"]["environment"]["DEMO_BANNER"]
    assert ui["env"]["MAX_CLAIM_CHARS"] == compose["ui"]["environment"]["MAX_CLAIM_CHARS"]
    banner = ui["env"]["DEMO_BANNER"]
    assert "SCRIPTED" in banner and "Synthetic data only" in banner and "60 minutes" in banner
    assert "ttl" not in api["env"] and api["env"]["DEMO_TTL_MINUTES"] == "60"


# ---------------- flyctl's own validator (skipped where flyctl is not installed, such as CI) ----------------

@pytest.mark.skipif(shutil.which("fly") is None, reason="flyctl not installed")
@pytest.mark.parametrize("name", ["fly.api.toml", "fly.ui.toml"])
def test_flyctl_validates_the_fly_configuration(name):
    env = {**os.environ, "FLY_API_TOKEN": os.environ.get("FLY_API_TOKEN", "placeholder-not-a-real-token")}  # the validator is local; it only wants a token to start
    r = subprocess.run(["fly", "config", "validate", "--strict", "--config", name], capture_output=True, text=True, cwd=ROOT, env=env, timeout=60)
    assert r.returncode == 0 and "Configuration is valid" in r.stdout, r.stdout + r.stderr
