# Plan: public scripted-model demo

**Status: a plan only. Nothing has been provisioned, deployed or paid for.** The goal is a public URL where anyone can try ClaimFlow AI **without any
API key or paid model access**. The model in this demo is scripted ([tests/smoke/smoke_server.py](../tests/smoke/smoke_server.py)): every answer is canned,
so it demonstrates the workflow, the checks and the review screen, **not** model quality.

## What already works (verified locally in Docker)
`docker compose -f docker-compose.demo.yml up --build` starts the real API, workflow, SQLite checkpoints and Streamlit UI on the scripted model, with no `.env` and no key
([evidence](verification.md#4-scripted-model-demo-in-docker)). Idle memory measured after three claims: API about 160 MiB, UI about 54 MiB (not measured under load).

## Decisions and gaps that need your approval
| # | Gap | Why it matters in public | Smallest fix | Needs |
|---|---|---|---|---|
| 1 | **No scripted-model banner** | Visitors must not think the answers come from a real model. | A banner at the top of `ui/review.py`, shown only when `DEMO_BANNER` is set; off by default. | small UI change |
| 2 | **No session isolation.** The claim list is global, so every visitor sees every claim. | Visitors would see each other's input. | Best: the UI creates a random session id and the API filters the list by it (about 30 to 50 lines, demo mode only). Cheaper and weaker: a shared demo with a clear notice "everything you type is visible to other visitors", plus a scheduled wipe. | small API and UI change, or accept the notice |
| 3 | **No input limit** in the app | A huge paste costs memory, and a flood could fill the disk. | Reverse-proxy limits (body of about 8 KB, request rate per IP) with no code change; later an app-level limit. | proxy config |
| 4 | **Runs as root** | A bug would give an attacker root in the container. | A four-line Dockerfile change (a user, a writable `/state`). **Tested in a scratch image**: the app serves a claim and keeps its state across a restart. | small Dockerfile change |
| 5 | **The embedding model downloads at first start** | A public host needs outbound internet at startup and is slow to wake. | Download the model while building the image. | small Dockerfile change |
| 6 | **State is a SQLite file** | Fine for a single instance; lost if the host has no disk. | Accept loss on redeploy (synthetic data), or use a small volume. | decision |

Synthetic data only: the page must say so, and visitors must be told not to enter personal data.

## Hosting options (estimates from web searches on 2026-12-28; **verify on each provider's pricing page before signing up**)
| Option | Shape | Estimated monthly cost | Notes |
|---|---|---|---|
| **Fly.io** | two small machines (API, UI) built from the Dockerfile | about $13 to $14 (shared 1 GB machine about $6.70 each; volumes $0.15 per GB-month). Sources disagree on the machine price. | Simple Docker deploys, HTTPS included, can stop machines when idle. |
| **Render** | two web services | free tier exists (750 instance-hours a month; sleeps after 15 minutes idle; free services cannot receive private network traffic, so the UI would need the API's public URL). Starter is reported at about $7 per service, so about $14 for two. | Free tier is awkward for two cooperating services. |
| **Google Cloud Run** | two services, scale to zero | a free tier exists; at this traffic likely $0 to a few dollars. Free-tier figures differ between pages. | No persistent disk, so state is lost on scale-to-zero (fine for a demo). Cold starts load the embedding model unless baked into the image. Needs a billing account. |
| **One small VPS** with `docker compose` and a reverse proxy | one machine runs both containers | typically $5 to $12 (not researched) | Most control (proxy limits, wipe cron) and the most to look after. |
| **Hugging Face Spaces** | a Docker Space (one container) | docs list CPU Basic as free, but several forum reports from 2026 say new free accounts cannot create one | Would need API and UI bundled into one container. Not recommended: access is uncertain. |

**Recommendation:** Fly.io (or one small VPS if you want proxy-level limits). A custom domain is optional (usually about $10 to $15 a year; not researched).
Set the provider's spend alert to the lowest value it allows, and use a card or plan with a hard limit if available.

## Safeguards to put in place
- **No key, no paid model:** the demo compose file has no `env_file`, the image has no key, and the scripted server never builds an API client. Verify with `env | grep -c ANTHROPIC` inside the container (expected 0). Block outbound traffic if the host allows it, once the model is baked into the image.
- **Resource limits:** memory limit about 512 MB per container and a CPU limit, a restart policy, and request timeouts.
- **Input and abuse limits:** body size, request rate per IP, and a connection cap at the proxy. Streamlit's own limits stay on.
- **Basic security:** HTTPS from the host, non-root user, no secrets, no claim text in logs (already tested), security headers at the proxy, a dependency scan (`pip-audit`) and an image scan before release (not run yet).
- **Data:** synthetic only, a visible notice, a scheduled wipe of the state volume.
- **Takedown:** one command to stop the services, and no credentials worth stealing on the host.

## Deployment verification (to run after deploying, and to paste into the README)
1. `GET /health` on the public URL returns 200 over HTTPS, and the UI loads with the **scripted-model banner**.
2. All six scenarios give the documented result through the public URL (script: `tests/smoke/smoke_ui.py` pointed at the public API, plus the six `POST /claims` checks).
3. An oversized body and a burst of requests are refused by the proxy.
4. `env | grep -c ANTHROPIC` is 0 in both containers, and the process runs as a non-root user.
5. Two browsers do not see each other's claims (only if fix 2 is made).
6. Record the date, commit SHA and URL in `docs/verification.md`, then put the URL in the README **labelled "scripted model"**.

## What I need from you
Which platform; whether I may make the small changes in rows 1, 2, 4 and 5 (each is guarded so default behaviour stays the same); who creates the account, billing and spend alert. I will not provision anything until you approve.
