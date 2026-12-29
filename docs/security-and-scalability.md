# Security and scalability: what exists, what does not, what production needs

This is a portfolio-scale system. It is not deployed, has not been load-tested and has not been security-tested. The table separates what is implemented from what is merely planned.

## What exists

| Concern | Safeguard | Evidence | Limit |
|---|---|---|---|
| **Secrets** | The key is read from the environment or a git-ignored `.env`. The image does not contain it. `.env.example` has placeholders only. | `.gitignore`, `.dockerignore`, [`.env.example`](../.env.example) | No secret manager. |
| **Secrets in logs** | JSON logs record event names, ids and error classes, not claim text or keys. | a test that logs a fake key and fake claimant name and asserts neither appears | Only the logging paths we wrote. |
| **LLM output** | Structured tool call validated by Pydantic. Citations must exist, have a valid role and be linked. A technical failure never becomes a decision. | [`verify.py`](../app/agents/verify.py), [`llm.py`](../app/core/llm.py) | Structural checks, not proof the cited clause supports the conclusion. |
| **Prompt injection** | Schema-constrained output, the assessor sees extracted fields rather than raw claim text, a regex scan, and plain-text rendering of claim-derived text in the UI. | tests with an injected claim and an HTML or Markdown payload | Layered, **not proven**. A determined attacker is untested. |
| **Human control** | The AI only recommends. Finalisation is one-time and needs a reviewer, and an override needs an outcome and a justification. | audit trail, lock tests | The reviewer name is free text. |
| **Cost exposure** | Bounded retries: at most 2 content attempts, 1 + `LLM_MAX_RETRIES` HTTP attempts and `MAX_CLAIM_RETRIES` manual retries, so at most about 30 requests per claim. | [README limitations](../README.md#limitations-honest) | No spending alert or budget cap in the code. |
| **Tests without a key** | The suite runs offline and a network guard allows only localhost. | CI | n/a |

## What does not exist (known gaps)

- **No authentication or roles.** Anyone who can reach the API can read and decide claims, and `reviewer` is not verified.
- **No input size limit by default.** `MAX_CLAIM_CHARS`, `MAX_REQUEST_BYTES` and claim-count caps exist but are **off unless set**; the public-demo compose file sets them. See [deployment plan](deployment-plan.md).
- **No rate limiting, TLS or CORS policy.** These would normally sit in a gateway.
- **No data protection.** Claim text is stored in SQLite in plain form, with no encryption, retention policy or deletion path. The data here is synthetic. Real claims contain personal data that falls under data-protection law.
- **No dependency or container scanning.** The image now runs as a non-root user (uid 10001). Dependencies are unpinned apart from one constraint (`tokenizers<1`), so builds are not fully reproducible; a lock file is the fix.
- **No per-user isolation in the normal mode.** `SESSION_ISOLATION=1` (demo mode) separates browser sessions, but it is a convenience for a public demo, not authentication: anyone can invent a session id.
- **No load test.** Nothing is known about throughput or latency under load.

## Architectural trade-offs

| Choice | Why | What it costs |
|---|---|---|
| **SQLite checkpoints** | One file, no server, resumable workflows. Fine for a demo. | Single writer. Claim listing reads the checkpoint store, because there is no claims table. |
| **In-process locks** | Simple and enough for one process. | With several workers, two reviewers could finalise the same claim, and a claim running in another worker would look interrupted. |
| **Synchronous processing** | Easy to reason about and debug. | A request holds a worker for the whole LLM call. There is no queue and no automatic retries. |
| **Local embeddings in Chroma** | No extra paid service. | The model downloads on first use, and the whole policy fits in context, so retrieval at this scale is easy. |
| **Manual `/retry` with a bound** | Cost stays predictable and a person decides. | Failed claims wait for a person. |

## What production would require (in priority order)

1. Authentication and roles, with the reviewer identity taken from the login, not typed in.
2. Input limits (size and type) and rate limiting at the gateway.
3. A claims table in a real database, with a unique constraint on finalisation, replacing in-process locks.
4. A job queue and workers for processing, with idempotency keys, so a crash cannot bill the same step twice.
5. Encryption at rest and in transit, a retention and deletion policy, and a data-protection review.
6. Observability (metrics, tracing and alerts) and a spend alert on the model account.
7. A real-model evaluation, a load test, a prompt-injection test suite and dependency and container scanning.
8. PDF/OCR ingestion and a registration country in the policy register.

None of these is started. Listing them is not a claim that the system is production-ready.

## Dependency lock, scans and the `orjson` and Chroma advisories (2026-12-29)

**Reproducible dependencies.** [`requirements.lock`](../requirements.lock) pins all 126 packages with SHA-256 hashes for every platform (a universal lock made with `uv pip compile`); the Dockerfile and CI install it with `pip install --require-hashes`.
`requirements.txt` stays the human-edited input. A fresh hash-checked virtual environment passes all offline tests, and the Docker image's installed versions match the lock exactly (the two lock entries it lacks are Windows- and browser-only).
Regenerate it deliberately, then re-run the tests and `scripts/predeploy_check.sh`.

**Scans** (`pip-audit` 2.10.1 on `requirements.lock`; Trivy on the built image, run without access to the Docker socket). They give the same result for the locked image as for the earlier one:

| Finding | Where | Applies to this app? | Fix? |
|---|---|---|---|
| **chromadb 1.5.9**: 4 advisories (2 critical, 2 high) | Python | **No.** They concern the Chroma **server** (its REST API, authentication, RBAC). This app uses Chroma **embedded** and never starts the server; no Chroma server process or port exists in any container | none released |
| **orjson 3.13.0**: 4 advisories (1 critical, 2 high) | Python (a Chroma dependency) | **Not reachable today** (analysis below) | none released; 3.13.0 is the newest version |
| pillow 13.0.0 (ImageMath on a crafted TIFF) | Python (a Streamlit dependency) | No: the app processes no images | none released |
| setuptools 70.3.0 (CVE-2025-47273, high) | image | **`pip`'s own vendored `pkg_resources`**, not an application dependency; nothing runs pip at runtime | needs a newer pip release |
| Debian 13 base: 53 high, 83 medium, 68 low | OS | util-linux, glibc, dpkg and others in the base image; the app does not call them directly | none available from Debian yet |

### The orjson critical advisory in detail
**What it is.** CVE-2026-120506 (PYSEC-2026-4406): `orjson.dumps()` can write past its buffer when serialising deeply nested arrays; affected 3.10.6 to 3.13.0. The other orjson advisories are in `dumps` of lists, `loads` key caching, and `loads` of a released memoryview.

**Is a fix available?** No. 3.13.0 is the latest release and the advisories list no fixed version. **Downgrading does not help**: older versions are affected by the other advisories, and Chroma requires a recent orjson.

**Who uses orjson here?** Only Chroma depends on it (plus the LangGraph and LangSmith client libraries). In Chroma, orjson is used only in its **HTTP server** and **HTTP client** modules. This app uses Chroma embedded, which does not touch them.

**Evidence that the vulnerable functions are never called** (neither proves it for ever; both are repeatable):
1. **The whole test suite:** every `orjson.dumps` and `orjson.loads` call was recorded while all 420 tests ran (real embedded Chroma retrieval, the workflow and its checkpoints, the API, the Streamlit screens, failure paths). **Zero calls.**
2. **The real servers:** the same recording ran inside the API and UI containers while the real-Chrome check and a scripted API session (all six scenarios, decisions, retries, limits, 404s, and the cleanup thread) ran. **Zero calls in both.**
3. **Static:** the LangGraph and Streamlit mentions are comments or a telemetry list; LangSmith is the tracing client and tracing is off (no `LANGSMITH_*` or `LANGCHAIN_*` variable is set).

**Mitigations considered**
| Option | Verdict |
|---|---|
| Upgrade | impossible today |
| Downgrade | not a fix |
| Uninstall orjson | **does not work**: Chroma imports it at start-up (`import orjson` fails) |
| Replace the package with a stand-in module | would ship a fake `orjson`; **not done** |
| **Runtime guard (adopted, 2026-12-30)** | `deploy/guard/sitecustomize.py` is on `PYTHONPATH` in the image, so Python loads it **before any application code**. It replaces `orjson.dumps` and `orjson.loads` with functions that raise (writing only `BLOCKED: orjson.<name>` to stderr, never data). Every package that uses orjson does `import orjson` and looks the function up at call time (checked: only Chroma imports it), so the guard covers them all, in the API, the UI and any other process in the image. Nothing in ClaimFlow's architecture changes. **Fail-closed trade-off:** if a future dependency really needs orjson, that request errors instead of running vulnerable native code; set `ALLOW_ORJSON=1` to switch it off after upgrading to a fixed release |
| **Tripwire (adopted)** | `tests/conftest.py` records every orjson call and every import of Chroma's server module, and **fails the test run** if either ever happens. A future change that makes the advisory reachable cannot pass CI unnoticed |
| Contain the damage (adopted) | the demo holds only synthetic data and no secrets; non-root user; all capabilities dropped; no new privileges; memory, CPU and process limits; the API is private; an ephemeral disk; an automatic 60-minute wipe |

**Assessment (final reachability review, 2026-12-30).** The critical orjson advisory is **not reachable** (zero calls in the suite and in live containers) **and is now blocked at runtime** in the deployed image (the guard, verified in both containers: a direct call raises, the real-browser check passes 15/15, offline retrieval works with no network, and there were 0 `BLOCKED` lines in the logs after a full session). The Chroma server advisories are not applicable at all.
The vulnerable native code can therefore not run in the deployed demo. **What the guard does not cover:** a plain local virtual environment (no `PYTHONPATH`; there the tripwire in the tests is the protection), other native bugs in other libraries, and anything that loads orjson's compiled module by a path other than `import orjson`. If a fixed orjson is released: update the lock, re-run the tests and scans, remove the accepted entries, and redeploy.
**Still needs your sign-off** (reduced to: accepting that the unfixed package stays installed but unusable).

**Other open items:** the Debian findings have no upstream fix; the pip-vendored setuptools needs a newer pip; scans must be re-run before any deployment (`scripts/predeploy_check.sh`).

## Rate limiting, cleanup and session privacy (demo mode)
Per-visitor and global rate limits, atomic claim admission, an automatic 60-minute cleanup and hashed session keys now exist (off unless configured); see [deployment-plan.md](deployment-plan.md).
They are per process and rely on one API machine. A session id is a convenience for separating visitors in a public demo, **not authentication**.

## Final risk register (2026-12-30)
| # | Risk | Likelihood and impact | Mitigation | Residual |
|---|---|---|---|---|
| 1 | orjson memory-safety advisories (one critical) | not reachable; if reached, could crash or corrupt the process | runtime guard (fails closed), CI tripwire, non-root, no secrets, ephemeral data | **low**; needs your sign-off |
| 2 | Chroma server advisories | none: no Chroma server exists in any container | embedded use only; tripwire fails if the server module is imported | none |
| 3 | Debian base packages (53 high, unfixed upstream) | not called by the app; would need a code-execution bug first | non-root, `cap_drop: ALL`, no new privileges, memory and process limits, private API, ephemeral disk | **low to medium** until Debian ships fixes; re-scan on every deploy |
| 4 | pip-vendored setuptools; pillow | not used at runtime | none needed | none |
| 5 | Abuse and cost: floods, traffic | possible on any public URL; Fly has **no hard cap** | per-visitor and global rate limits, claim and size limits, a hard connection limit on the UI, spend alert, a card with its own limit, kill switch | **medium** for outbound-traffic cost only |
| 6 | No authentication | anyone can use the demo | synthetic data only, sessions isolated, banner, data deleted after 60 minutes | accepted: the demo is not a real service |
| 7 | Limits and locks are per process | breaks silently if run as two machines | exactly one API machine (`--ha=false`, checked in the deploy steps) | **low**, operational |
| 8 | Unverified on the real platform | WebSockets through Fly's proxy, the `Fly-Client-IP` header, Streamlit behind a proxy, the build on Fly | local validation done; the post-deploy checklist tests each; shutdown is one command | **medium until the first deploy is verified** |
| 9 | Dependency drift | a future rebuild could change versions | hash-locked `requirements.lock`; `scripts/predeploy_check.sh` re-scans and fails on any new finding | low |
| 10 | Model quality is unmeasured | the demo answers are canned | the banner says so on every page; the README separates historical from current results | accepted; the real evaluation is separate |
