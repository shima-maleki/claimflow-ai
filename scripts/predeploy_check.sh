#!/bin/bash
# Pre-deployment gate for the public scripted-model demo. Run from the repository root.  Exit code 0 = every gate passed.
#   PYTHON=.venv/bin/python PIP_AUDIT=/path/to/pip-audit bash scripts/predeploy_check.sh
# Needs: Python with the project installed, Docker. Optional: pip-audit (else the dependency gate FAILS), flyctl (else config
# validation is reported as NOT DONE and fails when REQUIRE_FLY=1), playwright + Chrome (RUN_BROWSER=1 adds the real-browser check;
# BROWSER_PYTHON points at a Python that has playwright installed, default $PYTHON).
set -u
PY=${PYTHON:-python}; PIPAUDIT=${PIP_AUDIT:-pip-audit}; fail=0; TMP=$(mktemp -d)
step(){ echo; echo "== $1"; }; ok(){ echo "PASS  $1"; }; bad(){ echo "FAIL  $1"; fail=1; }; warn(){ echo "WARN  $1"; }

step "1. working tree is clean and on a known commit"
[ -z "$(git status --porcelain)" ] && ok "clean ($(git rev-parse --short HEAD) on $(git branch --show-current))" || bad "uncommitted changes: commit first so the deployed code is reproducible"

step "2. offline tests (no key, no network, incl. dependency tripwires)"
$PY -m pytest -q 2>&1 | tail -3; [ "${PIPESTATUS[0]}" -eq 0 ] && ok "tests" || bad "tests"

step "3. protected evaluation data and sealed runs are unchanged"
$PY -m eval.safeguards && $PY -m eval.runstore && ok "historical data intact" || bad "historical data changed"

step "4. the lock file is installable with hash checking"
$PY -m pip install --dry-run --require-hashes --no-deps -r requirements.lock >/dev/null 2>&1 && ok "requirements.lock verifies" || bad "requirements.lock does not verify"

step "5. compose files are valid; the API is private; no secrets are configured"
docker compose -f docker-compose.demo.yml config -q && ok "demo compose valid" || bad "demo compose invalid"
$PY - <<'PY' && ok "API publishes no port, no ANTHROPIC variable, no env_file" || bad "compose safety checks"
import sys, yaml
c = yaml.safe_load(open("docker-compose.demo.yml"))["services"]
text = open("docker-compose.demo.yml").read()
code = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
sys.exit(0 if "ports" not in c["api"] and "ANTHROPIC" not in code.upper() and "env_file" not in code else 1)
PY

step "6. image builds; runs as non-root"
docker compose -f docker-compose.demo.yml build >/dev/null 2>&1 && ok "image built" || bad "image build"
[ "$(docker run --rm claimflow-ai-api id -u 2>/dev/null)" = "10001" ] && ok "uid 10001" || bad "image does not run as uid 10001"

step "7. dependency and image scans against the accepted list"
if command -v "$PIPAUDIT" >/dev/null 2>&1 || [ -x "$PIPAUDIT" ]; then
  "$PIPAUDIT" -r requirements.lock --no-deps --disable-pip -f json -o "$TMP/pip-audit.json" >/dev/null 2>&1; ARGS="--pip-audit $TMP/pip-audit.json"
else bad "pip-audit not found (set PIP_AUDIT)"; ARGS=""; fi
docker save claimflow-ai-api -o "$TMP/image.tar" || bad "docker save"
for attempt in 1 2 3; do   # the scanner downloads its vulnerability database; a network hiccup should not fail the gate for good
  docker run --rm -v "$TMP":/scan aquasec/trivy:latest image --input /scan/image.tar --scanners vuln --format json \
    --output /scan/trivy.json --quiet >"$TMP/trivy.err" 2>&1 && [ -s "$TMP/trivy.json" ] && break
  warn "trivy attempt $attempt failed: $(tail -2 "$TMP/trivy.err" | tr '\n' ' ')"; rm -f "$TMP/trivy.json"; sleep 5
done
[ -s "$TMP/trivy.json" ] && ARGS="$ARGS --trivy $TMP/trivy.json" || bad "trivy scan (no result): the image was NOT scanned"
$PY scripts/check_advisories.py $ARGS && ok "no unaccepted HIGH/CRITICAL Python findings" || bad "NEW advisory: read it, then fix it or add it to scripts/accepted_advisories.txt with a reason"

step "8. Fly.io configuration"
if command -v fly >/dev/null 2>&1 || command -v flyctl >/dev/null 2>&1; then
  F=$(command -v fly || command -v flyctl)
  # flyctl checks the file locally but still demands a token to start; a placeholder is enough (it is never used to log in)
  for f in fly.api.toml fly.ui.toml; do FLY_API_TOKEN=${FLY_API_TOKEN:-placeholder-not-a-real-token} "$F" config validate --strict --config "$f" >/dev/null 2>&1 && ok "$f validates (local, strict)" || bad "$f failed 'fly config validate'"; done
else
  [ "${REQUIRE_FLY:-0}" = "1" ] && bad "flyctl not installed: the Fly configuration has NOT been validated" || warn "flyctl not installed: the Fly configuration has NOT been validated (set REQUIRE_FLY=1 to make this fail)"
fi

if [ "${RUN_BROWSER:-0}" = "1" ]; then
  step "9. real-browser check against the local demo stack"
  docker compose -f docker-compose.demo.yml up -d >/dev/null 2>&1
  for i in $(seq 1 40); do curl -sf http://localhost:8501/_stcore/health >/dev/null && break; sleep 2; done
  ${BROWSER_PYTHON:-$PY} tests/smoke/browser_check.py http://localhost:8501 "$TMP/shots" 2>&1 | tail -2; [ "${PIPESTATUS[0]}" -eq 0 ] && ok "browser check" || bad "browser check"
  docker compose -f docker-compose.demo.yml down -v >/dev/null 2>&1
fi

rm -rf "$TMP"; echo; [ $fail -eq 0 ] && echo "ALL GATES PASSED" || echo "GATES FAILED: do not deploy"; exit $fail
