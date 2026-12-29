# Fly.io deployment of the scripted-model demo (prepared, NOT deployed)

**Nothing here has been run against Fly.io.** No account, app, machine or volume exists, `flyctl` is not installed on the machine that prepared this, and the two configuration files
([fly.api.toml](../fly.api.toml), [fly.ui.toml](../fly.ui.toml)) have only been parsed and checked by tests, not by `fly config validate`. The commands below are for you to run, after your approval.

## Architecture
```
visitor ──HTTPS──▶ claimflow-demo-ui   (public, Streamlit, auto-stops when idle)
                        │  http://claimflow-demo-api.internal:8000   (Fly private network, IPv6)
                        ▼
                  claimflow-demo-api   (PRIVATE: no public address, scripted model, one machine only)
```
- **The API has no `[http_service]` and no `[[services]]`**, so Fly gives it no public address; Fly's own documentation says such an app "cannot be reached from the public internet" and needs no IPs. It listens on `::` because Fly's private network is IPv6.
- **The UI forwards the visitor's address** (Fly's `Fly-Client-IP` header) to the API as `X-Client-IP`, so rate limits apply per visitor, not to the UI as a whole.
- **State is on the machine's own disk, not a volume.** Fly's root filesystem is ephemeral, so claims are lost on restart or deploy. That is acceptable for synthetic demo data and is also what the 60-minute cleanup does anyway.
  A Fly volume would be mounted root-owned, and the container runs as uid 10001, so it could not write to it (the Fly documentation I read does not say how to handle this).
- **The API must be exactly one machine.** Two would each keep their own claims, and a visitor would see only some of theirs.

## Steps (to run after approval)
```bash
# one-time: install flyctl, sign in, add a card, set the spend alert (see "Spending controls")
fly apps create claimflow-demo-api            # names are global: change them in the toml files AND API_URL in fly.ui.toml
fly apps create claimflow-demo-ui
fly deploy --config fly.api.toml --ha=false --no-public-ips      # one machine; flag names: confirm with `fly deploy --help`
fly deploy --config fly.ui.toml  --ha=false
```
`[build] dockerfile` is relative to the app root and the build context defaults to the project root; the Fly documentation I read did not say what `--config` does to the context, so run from the repository root and check the first build log.

## Verification after deploying (nothing below has been done)
1. `fly ips list -a claimflow-demo-api` is **empty**; `fly machine list -a claimflow-demo-api` shows **one** machine.
2. `curl -sI https://<ui-app>.fly.dev` answers over HTTPS; `http://` redirects to HTTPS.
3. From outside Fly the API hostname does not resolve or connect (`curl https://claimflow-demo-api.fly.dev/health` fails).
4. `python tests/smoke/browser_check.py https://<ui-app>.fly.dev` passes in real Chrome (banner, limits, claim flow, two browsers isolated, no console errors).
5. The six scenarios give the documented results through the public URL, and 11 claim submissions from one address inside a minute get HTTP 429.
6. `fly logs` contains no session id and no claim text (a session id is never stored; claim ids carry only a hash).
7. Record the date, commit SHA and URL in [verification.md](verification.md); then put the URL in the README, **labelled "scripted model"**.

## Estimated monthly cost (Fly documentation read 2026-12-29; confirm on the pricing page)
| Item | Basis | Per month |
|---|---|---|
| API machine, always on | shared-cpu-1x, 512 MB: $3.69 (docs.fly.io). The pricing page lists a 512 MB preset at $4.39 and labels it shared-cpu-2x: the two pages **disagree** | **$3.69 to $4.39** |
| UI machine | same price while running, billed per second; it stops when idle. 10% uptime is about $0.40; stopped, only its root disk is billed ($0.15 per GB-month, about $0.2) | **$0.6 typical, up to $3.69 to $4.39 if always on** |
| Volumes, snapshots | none | $0 |
| IP addresses | shared IPv4 for the UI is free; the API has none | $0 |
| Outbound traffic | $0.02 per GB in North America and Europe, no free allowance | a few cents |
| Builds and registry | described as free "currently" | $0 |
| **Total** | | **about $4.3 to $5 typical; $7.4 to $8.8 if both machines run all month** (taxes not included) |

The Free plan gives "$5 of usage every month" once a card is on file. Per the documentation, **if usage passes $5 the whole month is billed at standard rates**, so a typical month could be $0 and an always-on month about $7.4 to $8.8.
Plan for **no more than about $9 a month**, plus any tax.

## Spending controls (what Fly offers, from its billing documentation)
| Control | Available? |
|---|---|
| Spend alert: an email at 90% and 100% of an amount you choose | **Yes.** "It only warns you. It doesn't stop your Machines... and it doesn't cap your bill." |
| **Hard spending cap** | **Not found.** The documentation says free allowances "don't cap your bill". |
| Automatic suspension at a threshold | **Not found** |
| Prepaid credit (minimum purchase $25) | exists, but I found nothing saying service stops when it runs out |
| Usage threshold charges (organisations created since 9 December 2026) | the card is charged ahead of month end; "Neither a usage threshold nor a spend alert caps your bill" |

**What actually bounds the cost here is the configuration, not a Fly setting:** at most two small machines (`--ha=false`, no autoscaling; `auto_start` only restarts an existing machine), a hard limit of 40 connections on the UI,
512 MB per machine, and the app's own rate limits and claim caps. The one open-ended cost is outbound traffic ($0.02 per GB): a flood of downloads could cost money, and Fly gives no way to cap it.
**Kill switch:** `fly scale count 0 -a claimflow-demo-ui` (and the same for the API) stops all machines; `fly apps destroy <app>` removes an app. Set the spend alert to a small figure (for example $10) on day one.

## What this does not cover
No custom domain or certificate handling beyond Fly's default hostname; no uptime monitoring; no image or dependency re-scan schedule (see [security-and-scalability.md](security-and-scalability.md)); WebSocket behaviour through Fly's proxy was not confirmed in the documentation I read
(Streamlit needs WebSockets), so the browser check after deployment matters.
