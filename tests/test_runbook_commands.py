"""Every command in the evaluation runbook uses flags that really exist. `--help` only: nothing runs, nothing is spent."""
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
RUNBOOK = (ROOT / "docs" / "evaluation-runbook.md").read_text()
COMMANDS = [l.split("#")[0].strip() for l in RUNBOOK.splitlines() if l.startswith("python -m eval.")]


def help_text(module, sub=None):
    cmd = [sys.executable, "-m", module] + ([sub] if sub else []) + ["--help"]
    return subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT, timeout=120).stdout


def test_the_runbook_has_the_expected_commands():
    mods = [c.split()[2] for c in COMMANDS]
    assert mods.count("eval.run_all") == 4 and mods.count("eval.uncertainty_eval") == 2
    assert mods.count("eval.faithfulness") == 3 and "eval.retrieval_eval" in mods and "eval.runstore" in mods


@pytest.mark.parametrize("module,sub", [("eval.run_all", None), ("eval.uncertainty_eval", None), ("eval.faithfulness", "prepare"),
                                        ("eval.faithfulness", "judge"), ("eval.faithfulness", "agree")])
def test_every_flag_in_the_runbook_exists(module, sub):
    h = help_text(module, sub)
    for c in COMMANDS:
        parts = c.split()
        if parts[2] != module or (sub and parts[3] != sub):
            continue
        for flag in re.findall(r"--[a-z][a-z-]*", c):
            assert flag in h, f"{flag} is not accepted by {module} {sub or ''}"


def test_every_paid_command_has_a_budget_and_the_heldout_one_is_confirmed():
    for c in COMMANDS:
        if "eval.run_all" in c or "eval.uncertainty_eval" in c or " judge " in c:
            assert "--budget-usd" in c, c
    held = [c for c in COMMANDS if "--set heldout" in c]
    assert len(held) == 1 and "--confirm-heldout" in held[0]


def test_the_budget_caps_add_up_as_stated():
    caps = [float(m) for c in COMMANDS for m in re.findall(r"--budget-usd ([0-9.]+)", c)]
    assert sorted(caps) == sorted([0.25, 2.0, 2.0, 2.0, 1.5, 1.5, 0.5]) and round(sum(caps), 2) == 9.75
