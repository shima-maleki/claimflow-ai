"""The advisory gate fails on anything not explicitly accepted. Uses small fixtures: no scanner, no network."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("check_advisories", ROOT / "scripts" / "check_advisories.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)

ALLOW = {"CVE-2026-1", "CVE-2026-2"}
PIP = {"dependencies": [{"name": "a", "version": "1", "vulns": [{"id": "PYSEC-1", "aliases": ["CVE-2026-1"]}]},
                        {"name": "b", "version": "2", "vulns": []}]}


def trivy(*findings):
    return {"Results": [{"Class": "lang-pkgs", "Vulnerabilities": [
        {"PkgName": n, "InstalledVersion": "1", "VulnerabilityID": i, "Severity": s} for n, i, s in findings]},
        {"Class": "os-pkgs", "Vulnerabilities": [{"PkgName": "libc", "InstalledVersion": "1", "VulnerabilityID": "CVE-OS", "Severity": "HIGH"}]}]}


def test_an_accepted_alias_passes():
    new, stale, _ = gate.check(PIP, None, ALLOW)
    assert new == [] and stale == ["CVE-2026-2"]  # the unused accepted id is reported as stale


def test_a_new_pip_audit_advisory_fails():
    pip = {"dependencies": PIP["dependencies"] + [{"name": "c", "version": "3", "vulns": [{"id": "PYSEC-9", "aliases": []}]}]}
    new, _, _ = gate.check(pip, None, ALLOW)
    assert len(new) == 1 and "c 3" in new[0]


def test_trivy_gates_python_high_and_critical_only():
    new, _, os_counts = gate.check(None, trivy(("x", "CVE-2026-1", "HIGH"), ("y", "CVE-NEW", "CRITICAL"), ("z", "CVE-LOW", "LOW")), ALLOW)
    assert [n.split(":")[0] for n in new] == ["trivy CRITICAL"] and "y" in new[0]
    assert dict(os_counts) == {"HIGH": 1}  # OS findings are reported, never gated


def test_the_committed_accepted_list_parses_and_every_entry_has_a_reason():
    path = ROOT / "scripts" / "accepted_advisories.txt"
    ids = gate.accepted(path)
    assert {"CVE-2026-120506", "CVE-2026-45829", "CVE-2026-137940", "CVE-2025-47273"} <= ids
    for line in path.read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            assert "#" in line and len(line.split("#", 1)[1].strip()) > 10, line
