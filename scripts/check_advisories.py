"""Compare pip-audit and Trivy results with the accepted list. Exit 1 if any unaccepted HIGH/CRITICAL Python finding exists.

    python scripts/check_advisories.py --pip-audit pip-audit.json --trivy trivy.json [--allow scripts/accepted_advisories.txt]

pip-audit has no severity, so EVERY pip-audit advisory must be accepted. For Trivy only lang-pkgs HIGH and CRITICAL count as failures;
OS-package findings are summarised (the base image has unfixed ones; they are reported, not gated).
"""
import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path


def accepted(path: Path) -> set[str]:
    return {m.group(1) for line in path.read_text().splitlines() if (m := re.match(r"^\s*([A-Za-z0-9-]+)\s*(?:#.*)?$", line)) and not line.lstrip().startswith("#")}


def pip_audit_findings(data) -> list[tuple[str, str, set[str]]]:
    return [(d["name"], d["version"], {v["id"], *v.get("aliases", [])}) for d in data["dependencies"] for v in d.get("vulns", [])]


def trivy_findings(data):
    py, os_counts = [], Counter()
    for r in data.get("Results", []):
        for v in r.get("Vulnerabilities") or []:
            if r["Class"] == "lang-pkgs" and v["Severity"] in ("HIGH", "CRITICAL"):
                py.append((v["PkgName"], v["InstalledVersion"], {v["VulnerabilityID"]}, v["Severity"]))
            elif r["Class"] == "os-pkgs":
                os_counts[v["Severity"]] += 1
    return py, os_counts


def check(pip_audit, trivy, allow: set[str]):
    new, seen = [], set()
    for name, ver, ids in pip_audit_findings(pip_audit) if pip_audit else []:
        seen |= ids
        if not ids & allow:
            new.append(f"pip-audit: {name} {ver} {sorted(ids)}")
    os_counts = Counter()
    if trivy:
        py, os_counts = trivy_findings(trivy)
        for name, ver, ids, sev in py:
            seen |= ids
            if not ids & allow:
                new.append(f"trivy {sev}: {name} {ver} {sorted(ids)}")
    return new, sorted(allow - seen), os_counts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pip-audit"), ap.add_argument("--trivy")
    ap.add_argument("--allow", default="scripts/accepted_advisories.txt")
    a = ap.parse_args()
    pa = json.loads(Path(a.pip_audit).read_text()) if a.pip_audit else None
    tv = json.loads(Path(a.trivy).read_text()) if a.trivy else None
    new, stale, os_counts = check(pa, tv, accepted(Path(a.allow)))
    print(f"unaccepted findings: {len(new)}")
    for n in new:
        print("  NEW", n)
    if stale:
        print("accepted entries no longer found (remove them if the dependency was fixed):", stale)
    if os_counts:
        print("OS-package findings (reported, not gated):", dict(os_counts))
    sys.exit(1 if new else 0)


if __name__ == "__main__":
    main()
