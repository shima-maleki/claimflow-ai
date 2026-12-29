# Public scripted-model demo: safeguards, hosting comparison and recommendation

**Status: safeguards built and verified locally; nothing provisioned, deployed or paid for.** The goal is a public URL where anyone can try ClaimFlow AI with **no API key and no paid model access**.
The model in the demo is scripted ([tests/smoke/smoke_server.py](../tests/smoke/smoke_server.py)): every answer is canned. It demonstrates the workflow, the checks and the review screen, **not model quality**.

Run it locally: `docker compose -f docker-compose.demo.yml up --build`, then open http://localhost:8501.

## Safeguards (all off by default, so the normal application behaves as before)
| Safeguard | How | Verified |
|---|---|---|
| **Scripted-model banner** | `DEMO_BANNER` shows a warning at the top of every page: canned answers, no real accuracy, synthetic data only | tests; two container sessions both show it |
| **Session isolation** | `SESSION_ISOLATION=1`: the UI creates a random id per browser session; the API prefixes the claim id with it, lists only the caller's claims, and answers **404** (same as "not found") for another session's claim on read, decision and retry. A missing or malformed id is a 400 | 12 API tests incl. prefix-collision and forgery cases; end to end in containers (A sees 1, B sees 0, B gets 404) |
| **Non-root container** | image runs as uid 10001; `/state` is owned by that user; `cap_drop: ALL`, `no-new-privileges` | `id -u` = 10001 in both containers |
| **Pre-packaged embedding model** | downloaded at build time into the image, as the app user | retrieval works with `--network none` |
| **Input limits** | claim text 2,000 characters (API and text box), request body 16 KB on every endpoint, 20 claims per session, 300 claims in total (then HTTP 503 until the volume is wiped) | tests; 2,001 chars and 20 KB bodies refused (413); 21st claim refused (429) |
| **Resource limits** | 512 MB and 0.5 CPU per container, 200 processes, restart policy | `docker inspect` |
| **Rate limiting** | per visitor: 120 requests and 10 claim/decision/retry requests a minute; 60 writes a minute in total (against a visitor who rotates addresses); `/health` exempt. The UI forwards the visitor's address (Fly's `Fly-Client-IP`) so limits are per visitor | 9 tests incl. concurrency and malformed-address cases; 11th write from one address got HTTP 429 in a container |
| **Claim limits under concurrency** | admission is atomic: a claim is counted once, from the store or from an in-flight reservation | 40 parallel requests against a 5-claim allowance: exactly 5 accepted, exactly 5 stored; total cap 8 held across sessions; the lock removal is caught by the tests |
| **Scheduled cleanup** | `DEMO_TTL_MINUTES=60`: a background thread deletes claims older than that (never one being processed) and logs only a count | unit tests with a fake clock; in a container (TTL 1 minute) 2 claims were gone after 65 seconds |
| **Private backend** | the compose API publishes no port; on Fly the API has no public service at all | host cannot reach the API; the UI container can |
| **Session ids kept out of logs** | the API stores and logs only a one-way hash of the session id (claim ids carry the hash); rejected values are not echoed | tests over log records, stdout and stderr; 0 matches in container logs |
| **No API key, no paid access** | no `env_file`, no `ANTHROPIC_*` variable, the scripted server never builds an API client | test; `env` shows 0 such variables in both containers |
| **Synthetic data only** | stated in the banner and the sidebar; visitors are told not to enter personal data | text checked in tests |

**Limits of these safeguards.** Not covered: TLS (the host provides it), a chunked request body without a `Content-Length` (refused with 411 when a size limit is set, but only by this app, not by a proxy), several API workers (limits, locks and cleanup are per process, so the API must be one process on one machine), and traffic flooding (outbound bandwidth is the one cost nothing here caps).
Dependency and image scans are in [security-and-scalability.md](security-and-scalability.md); the real-browser check is in [verification.md](verification.md#6-pre-deployment-hardening-2026-12-29). A reload creates a new browser session, so a visitor's claims disappear from their view (the data stays on the volume until the wipe).
The 300-claim cap means one abusive visitor can fill the demo for everyone; a per-IP limit at the proxy is the real fix.

## Hosting comparison (official pages, read 2026-12-29; prices change, so confirm before signing up)
Needs: two containers (API, UI), WebSockets (Streamlit), one API instance (SQLite state; two API instances would each have their own claims), HTTPS, low maintenance, low and predictable cost.
Measured need: about 160 MiB (API) and 54 MiB (UI) idle, limited to 512 MB each.

| | **Fly.io** | **Render** | **Google Cloud Run** | **Small VPS** (Hetzner / DigitalOcean) |
|---|---|---|---|---|
| **Cost for this demo** | two 512 MB machines, always on **$7.38**/month (shared-cpu-1x 512 MB = $2.19 + 256 MB extra RAM at $6/GB = $3.69 each; the $4.39 on the pricing page is the *2x* preset); no volume is used. Stopped machines cost only their disk. A $5 monthly credit with the Free plan was reported; verify | Free: $0. Paid: "Less than 1 CPU", 512 MB, **$7**/month per service, so about **$14**; a 1 CPU, 2 GB service is $25 | pay per use: free tier 180,000 vCPU-s, 360,000 GiB-s and 2 M requests a month; then $0.000024 per vCPU-s, $0.0000025 per GiB-s, $0.40 per M requests. Scale-to-zero is about **$0 to a few dollars**; keeping one instance warm is about $6.50 per service (my arithmetic, 0.5 vCPU, 0.5 GiB) | Hetzner CPX12 (1 vCPU, 2 GB, 40 GB) from **€9.99**/month excl. VAT in HEL (€11.99 FSN/NBG); DigitalOcean 1 vCPU, 2 GiB, 50 GiB **$12**/month. Cheaper Hetzner CX23 (4 GB, €5.99) was shown as unavailable |
| **Free option** | $1 trial credit (7 days) with no card | 750 instance-hours a month, **sleeps after 15 min** (about 1 min to wake), **no persistent disk**, and a free service **cannot receive private network traffic**, so the API would have to be public | yes (above); a billing account is normally required (not stated on the pricing page) | none |
| **Docker compatibility** | yes: `fly deploy` builds from the Dockerfile | yes: Docker builds | yes, but the pricing page describes deploying from source; a prebuilt image works too (not stated there) | full: you run `docker compose` yourself |
| **Persistent storage** | volumes, $0.15 per GB-month, attached to one machine; snapshots $0.08 per GB-month (10 GB free) | disk $0.25 per GB-month, **paid services only** | **none found**: the pricing page lists only ephemeral disk. State is lost when the instance goes away | local disk included; snapshots €0.0143 per GB-month (Hetzner) or $0.06 (DigitalOcean) |
| **Security** | HTTPS on the app hostname; a shared IPv4 is free; the API can stay on the private network | HTTPS included; private networking only between paid services | HTTPS included; IAM; needs `max-instances=1` for the API | **you** configure the firewall, TLS (for example Caddy), updates and SSH |
| **Maintenance** | low: `flyctl`, no OS to patch | lowest: git-based deploys | medium: GCP project, billing, Artifact Registry, IAM | **highest**: OS patches, Docker, backups, monitoring |
| **Cost control** | no hard cap found on the pricing pages; set an alert | fixed monthly price per service | budgets alert but do not stop spending; scale-to-zero keeps idle near $0 | a fixed monthly price (bills are capped per server) |
| **Egress** | $0.02/GB (NA, EU), no free allowance | small included allowance, then $0.15/GB | 1 GiB a month free (North America) | 20 TB (Hetzner EU), 2,000 GiB (DigitalOcean) |

## Recommendation: **Fly.io**, two small machines
It is the simplest option that is both reliable and cheap for this project: it builds from the Dockerfile you already have, gives HTTPS and a persistent volume without managing a server, lets the API stay off the public internet, and costs about $8 to $9 a month (possibly less with the free credit).
- **Fallback: Render, two paid services (about $14).** Even less to operate (git deploys, fixed price), but dearer, and its free tier is unsuitable (sleeping, no disk, public API).
- **Not first choice: Cloud Run.** Cheapest at idle, but it has no persistent disk, needs `max-instances=1` for the API, cold starts reload the app, and billing and IAM add setup. Fine if you accept that all claims vanish on scale-down.
- **Not first choice: a VPS.** About the same money as Fly.io but you maintain the operating system, firewall and TLS. Choose it only if you want proxy-level rate limiting or full control.
Whichever you pick: set a spend alert on day one, add rate limiting (platform setting or proxy), and schedule a wipe of the demo volume.

## Fly.io: configuration prepared, cost and spending controls
See [deployment-fly.md](deployment-fly.md): `fly.api.toml` (private API) and `fly.ui.toml` (public UI), estimated **about $4.3 a month typical, $7.38 if both machines run all month**, and **no hard spending cap exists** (only an email spend alert), so the cost is bounded by configuration and a kill switch, not by Fly.

## Deployment checklist (after you approve; nothing has been done)
1. Create the account and spend alert; I will not handle payment details.
2. Deploy the two services from this repository with the environment in `docker-compose.demo.yml`.
3. Verify over HTTPS: `/health`; the banner on the page; the six scenarios; two browsers do not see each other's claims; an oversized body and a long text are refused; `env | grep -ci anthropic` is 0; the process is not root.
4. Record the date, commit and URL in `docs/verification.md`, then put the URL in the README, **labelled "scripted model"**.
