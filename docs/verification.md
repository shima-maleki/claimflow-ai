# Verification evidence

What was actually run, on which commit, and what it does and does not show. Nothing here needed an API key or made a paid call.

> **Scope.** These are *retrieval* and *container* checks. They say nothing about decision accuracy, citation faithfulness, latency or cost of the current implementation, which has **not been evaluated against a real model** ([evaluation status](evaluation-status.md)).

## 1. Retrieval evaluation (local, free)

| | |
|---|---|
| **Run on** | `main` at `f6a8120` (2026-12-10). The same script was also run on the `v1.0-mvp` tag (`4a393ff`) and gave identical numbers, so retrieval did not change in the rewrite. |
| **Command** | `python -m eval.retrieval_eval` ([source](../eval/retrieval_eval.py)) |
| **Environment** | Python 3.13, fresh virtual environment from `requirements.txt`, chromadb 1.5.9, Chroma's default local embedding model |
| **Dataset** | `data/claims/` (40 synthetic labelled claims) against 5 synthetic policies (`data/policies/`). **37 claims are scored**; 3 are skipped because they have no matching policy, no expected clauses or no incident description. |
| **Query** | The claim's *labelled* `incident_description`, filtered to the claim's product. It is **not** the model-extracted text. |
| **Gold answer** | The clauses listed in each claim's `expected_clauses`, minus clauses the deterministic rules handle (period and reporting clauses), which are not retrieval's job. |

**Similarity only (v1): top-k retrieval**

| Recall@1 | Recall@3 | Recall@5 | At least one right clause @5 |
|---|---|---|---|
| 51% | 70% | 78% | 89% |

**Combined method (v2, what the app uses): top-3 coverage clauses plus *all* exclusions and conditions of the product**

| Recall | Clauses passed to the assessor (average) |
|---|---|
| 96% | 13.1 |

The 96% is **not** a Recall@5. The combined method returns about 13 clauses, not 5, so it is not comparable with the top-k rows above. It is a recall over a much larger set.

Recall is averaged per claim: the share of that claim's expected clauses that were retrieved. The exact output is in [`docs/evidence/retrieval_main_f6a8120.txt`](evidence/retrieval_main_f6a8120.txt). It is a plain record of this run and is not covered by the checksum manifest, which applies only to the historical evaluation results in `eval/results/`.

**How to read it**
- Similarity alone misses most *exclusion* clauses, because they share little vocabulary with the incident story (for example `A-3.4`, `D-3.7`, `E-3.6`). That is why the system always attaches every exclusion and condition.
- **v2 is not a hard test.** About 13 clauses per claim is close to a whole policy, so a high v2 recall is largely built in.
- **Historic figure, kept separate.** The Step 7 report ([eval-report.md](eval-report.md)) states retrieval recall of 99%, and the architecture note says "78% to 99%". That figure came from the full pipeline run on its own set. The 96% above is this script's number. The two use different measures and I have **not reconciled them**; neither replaces the other.

**Limitations of this evaluation**
- Synthetic claims and policies written by one author. The gold clauses were also labelled by that author.
- Queries use the gold incident description, so extraction errors are excluded. Real retrieval quality will be lower.
- v2 was designed after looking at v1's misses on this same set. There is no held-out set.
- Only recall is measured. Ranking quality (such as MRR) and answer quality are not.

## 2. Docker build and runtime (no API calls)

| | |
|---|---|
| **Run on** | `main` at `f6a8120`, Docker Desktop 29.5.2, macOS on arm64 |
| **Key** | A placeholder copied from `.env.example`. No claim was submitted, so nothing could reach the model. |

| Step | Result |
|---|---|
| `docker compose build` | Both images built (about 1.4 GB each). |
| `docker compose up -d` | `api` and `ui` containers running. |
| `GET /health` on :8000 | `{"status":"ok"}`, HTTP 200 |
| `GET /claims` | `[]`, HTTP 200 (empty queue on a fresh volume) |
| `GET /claims?status=awaiting_review` | `[]`, HTTP 200 |
| UI health on :8501 | `ok`, HTTP 200 |
| UI container calling `http://api:8000/health` | `{"status":"ok"}`, so service-to-service networking works |
| `docker compose down -v` | Containers, network and volumes removed cleanly. |

**Not verified in Docker:** processing a claim (needs a model), persistence of paused claims across a container restart, behaviour with a real key, a multi-platform build, and the UI in a real browser.

## 3. Offline regression tests (at `main` `65ff3d5`)
297 tests passed with no key and no network. The current count is in section 5.

## 4. Scripted-model demo in Docker (hardened)

Run on 2026-12-29 on branch `completion/final-evaluation`; Docker Desktop 29.5.2, macOS arm64. `docker compose -f docker-compose.demo.yml up --build`: the real API, workflow, SQLite checkpoints and UI image, with the scripted model. No `.env`, no key, no API call.

| Check | Result |
|---|---|
| Six scenarios through the API in the container | `NOISE` needs_info (1 question suppressed) · `DATES` needs_info (1 contradiction, none suppressed) · `CLEAR` covered · `BADROLE` fallback · `EXPIRED` not_covered by the rules · `FAIL` HTTP 503 `failed`, then the retry gave covered |
| Original 36 UI checks, end to end, through the container API **with session isolation on** | 36/36 pass |
| Human decisions | accept closed a claim as `covered`; refer closed another as `referred`; a second finalisation was refused (409) |
| Restart the API container; `down` then `up` (volume kept) | claims and decisions survived both (start time confirmed changed) |
| Process user | uid 10001 in both containers; the state folder is owned by that user |
| Secrets | 0 `ANTHROPIC` environment variables in either container |
| Limits (`docker inspect`) | 512 MB, 0.5 CPU, 200 processes, `cap_drop: ALL`, `no-new-privileges`, not privileged, restart `unless-stopped` |
| Embedding model with **no network** (`--network none`) | retrieval works, so the model is in the image (about 167 MB of cache) |
| Session isolation through the container | A lists 1 claim, B lists 0; B gets 404 reading or deciding A's claim; a request without a session id gets 400; two UI sessions have different ids and both show the banner |
| Input limits | 2,001-character text and a 20 KB body both refused (413); the 21st claim in a session refused (429) |
| Memory after use | API about 148 MiB, UI about 54 MiB (of 512 MiB; not under load) |
| **Original `docker-compose.yml`** (real-model path), placeholder key, no claim submitted | builds; `/health` 200; `/claims` 200; UI 200; runs as uid 10001; the database file is created and writable on the volume |
| Original compose file without a `.env` | fails at once with `env file .../.env not found` |

**A defect found and fixed while doing this.** `requirements.txt` was unpinned, so a fresh build installed `tokenizers` 1.0.1, which removed `Tokenizer.enable_truncation`, and Chroma's default embedding then fails
(`AttributeError`). The earlier demo did not notice because the scripted server fakes retrieval, and the real Docker path could not have processed a claim. Fix: `tokenizers<1` in `requirements.txt` (a constraint, not a new dependency).
It also means any CI run or new clone installing unpinned dependencies would have broken; a lock file is the proper long-term fix.

**Still not verified:** processing a claim with a real key in Docker, a multi-platform build, behaviour under load, rate limiting, the UI in a real browser, and any cloud deployment.

## 6. Pre-deployment hardening (2026-12-29)

Branch `completion/final-evaluation`; Docker Desktop 29.5.2 on macOS arm64; real Google Chrome 159 driven by Playwright. Scripted model throughout; no API calls; nothing deployed.

| Check | Result |
|---|---|
| **Real browser** (`tests/smoke/browser_check.py`) | **15/15**: banner visible at the top and worded correctly; the sample picker replaced by the scripted-demo hint; typing 2,100 characters keeps 2,000; a claim is processed and shows source, uncalibrated confidence and the facts table; an override with a weak justification is refused; a justified override closes the claim and keeps the AI recommendation; a second browser shows the banner but **not** the first browser's claim; a reload starts a new session; the browser only ever contacts the UI host; no JavaScript errors. My first two runs reported 13/15 and 14/15 because the script read the page before it had rendered (my bug, not the application's); I fixed the waits and re-ran. |
| Backend private | host to API: unreachable; UI container to API: 200 |
| Isolation through the container | A lists 1, B lists 0; B gets 404 reading or deciding A's claim; no session id gives 400; the claim id carries a 24-character hash, not the session id |
| Rate limit | 12 claim submissions from one address in a minute: 10 accepted, 2 refused (429); another address unaffected; `/health` never limited; oversize text and body refused (413) |
| Claim limits under concurrency (container, 40 parallel requests) | one session, allowance 5: **5 accepted, 35 refused**; total cap 8: **8 stored** |
| Scheduled cleanup (container, TTL 1 minute) | 2 claims created; 0 left after 65 seconds |
| Session ids in logs | 0 occurrences of either session id in the API and UI container logs; no lines mentioning the session or client-address headers |
| Process | uid 10001 in both containers; 0 `ANTHROPIC` variables |
| IPv6 | the scripted API binds `::` (needed for Fly's private network) and answers on `[::1]` |

**Not verified:** anything on Fly.io itself (no account, no `flyctl`, no `fly config validate`); WebSockets through Fly's proxy; per-visitor limits with real `Fly-Client-IP` headers (tested with a stub header only); behaviour under load; a re-scan after the final build.

## 7. Final-stage checks (2026-12-29)

| Check | Result |
|---|---|
| **Dependency lock** (`requirements.lock`, 126 packages, SHA-256 hashes, all platforms) | a fresh virtual environment installed with `--require-hashes` passes the whole suite; the Docker image built from it has exactly the locked versions; CI installs the lock |
| `pip-audit` on the lock, Trivy on the image | 9 advisories in 3 Python packages (all assessed, see [security](security-and-scalability.md)); 0 fixable Python findings other than a pip-vendored `setuptools`; 53 high Debian findings with no upstream fix |
| **orjson critical advisory** | no fixed release exists. Uninstalling it breaks Chroma. **Zero orjson calls** in the 420-test run and inside the running API and UI containers under real traffic; a suite-wide tripwire now fails CI if that changes |
| Advisory gate (`scripts/check_advisories.py`) | 0 unaccepted findings against `scripts/accepted_advisories.txt`; 4 unit tests, including a new advisory failing the gate |
| Screenshots | four unedited real-Chrome screenshots of the **scripted** demo in `docs/media/`, each labelled; 15/15 browser checks in the run that made them |
| Fly.io configuration | parsed and tested only; `fly config validate` **not run** (no `flyctl`) |
| Evaluation runbook | every command's flags checked against the real `--help`; every paid command has a budget; **no paid call made** |

## 8. Offline regression tests
All offline tests pass with no key and no network (the original 297 are unchanged); the count is in the pull-request summary and in CI.

## 9. Final reachability review, flyctl and the runtime guard (2026-12-30)

| Check | Result |
|---|---|
| orjson: who imports it | only Chroma (`import orjson` in its HTTP server and client modules); no `from orjson import ...` anywhere, so replacing `orjson.dumps` / `orjson.loads` at start-up covers every caller |
| orjson: **runtime guard** (`deploy/guard/sitecustomize.py`, on `PYTHONPATH` in the image) | active in the API and UI containers; a direct call inside the container raises `RuntimeError: orjson.dumps is disabled`; real Chrome 159: **15/15**; offline retrieval with `--network none` works under the guard; **0** `BLOCKED` lines in the logs after a full session; the original (real-model) compose file also starts and answers `/health` and `/claims`; kill switch `ALLOW_ORJSON=1` tested |
| `flyctl` v0.5.43 installed (Homebrew) | `fly config validate --strict` on `fly.api.toml` and `fly.ui.toml`: **both valid**. It rejected a wrong port type and an invalid machine size; it did **not** flag an unknown top-level key. Validation is local: no account exists and none was contacted |
| flyctl deploy flags | `--ha`, `--no-public-ips` and `--config` exist in this version (`fly deploy --help`) |
| Fly pricing re-checked on the official pages | shared-cpu-1x at 512 MB = $2.19 (256 MB preset) + 256 MB extra RAM at $6.00/GB = **$3.69**, which matches the documentation's figure; the pricing page's $4.39 row is the 2x preset. Neither page has an effective date |
