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

## Scans run on 2026-12-29 (before any deployment)
Tools: `pip-audit` 2.10.1 on the image's 124 installed Python packages, and Trivy on the saved image (`aquasec/trivy`, run without access to the Docker socket). A fresh build resolves different versions over time, so **re-run both before deploying**.

| Finding | Where | Applies to this app? | Fix available? |
|---|---|---|---|
| **chromadb 1.5.9**: 4 advisories (2 critical, 2 high) | Python | They concern the Chroma **server** (its REST API, authentication, RBAC). This app uses Chroma **embedded** (`EphemeralClient` / `PersistentClient`) and never starts the Chroma server | none yet |
| **orjson 3.13.0**: 4 advisories (1 critical, 2 high) in `dumps` / `loads` | Python (a Chroma dependency, loaded by the API) | **Cannot be ruled out.** Claim-derived text reaches Chroma queries; the advisories need attacker-shaped lists or memoryviews, which this code does not construct, but I did not prove that | none yet |
| pillow 13.0.0 (ImageMath, crafted TIFF) | Python (a Streamlit dependency) | No: the app processes no images | none yet |
| pip's vendored urllib3 and msgpack (2 high) | image | the base image's pip | **fixed**: the Dockerfile now upgrades pip first |
| setuptools 70.3.0 (CVE-2025-47273), 1 high | image | reported by Trivy, but I could not find it on the final filesystem (`pip show setuptools`: not installed) | a fix exists (78.1.1); location unresolved |
| Debian 13 packages: 53 high, 83 medium, 68 low | OS | util-linux, glibc, dpkg and others in the base image; none is run by the app directly | **none fixed upstream** at the time |

**What limits the damage:** the demo holds only synthetic data and no secrets; the image runs as a non-root user with all capabilities dropped, no new privileges, a memory and process limit, and an ephemeral disk; the API is private; there is no real API key.
Remaining risk: the unfixed orjson and Debian findings, and no lock file, so the next build may pick up other versions. Neither was a reason to block the demo, but neither is closed.

## Rate limiting, cleanup and session privacy (demo mode)
Per-visitor and global rate limits, atomic claim admission, an automatic 60-minute cleanup and hashed session keys now exist (off unless configured); see [deployment-plan.md](deployment-plan.md).
They are per process and rely on one API machine. A session id is a convenience for separating visitors in a public demo, **not authentication**.
