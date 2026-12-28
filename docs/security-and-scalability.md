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
