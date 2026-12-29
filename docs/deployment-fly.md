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

## 0. Gates before anything is deployed
1. **Open blockers** (listed in the pull-request summary) are closed, in particular **your written decision on the accepted `orjson` residual risk** ([security doc](security-and-scalability.md#the-orjson-critical-advisory-in-detail)).
2. `REQUIRE_FLY=1 PYTHON=.venv/bin/python PIP_AUDIT=$(command -v pip-audit) bash scripts/predeploy_check.sh` prints **ALL GATES PASSED**. Step 8 of the script runs `fly config validate`, so it needs `flyctl` (below).
3. You have approved the deployment, the platform and the monthly figure in writing. **None of the commands below has been run.**

## 1. Account setup (you do this; I will not handle payment details)
1. Create an account at https://fly.io. Fly requires a valid card on file for most accounts. **Use a card with its own spending limit** (many banks issue virtual cards with a limit): Fly has no hard cap, so this is the only true ceiling.
2. Install the command-line tool and sign in:
   ```bash
   brew install flyctl          # macOS; other systems: see Fly's install page
   fly auth login
   ```
3. Create a **separate organisation** for the demo, so its billing, alerts and private network are isolated from anything else you run:
   ```bash
   fly orgs create claimflow-demo
   ```
4. **Spend alert** (do this before the first deploy): in the Fly dashboard, open the organisation's **Billing** page and set a spend alert of **$10** (the billing documentation describes an email at 90% and 100% of the amount you choose; I could not verify the exact menu wording).
   It only warns: it does not stop anything and does not cap the bill. Confirm that billing emails reach you. Leave "usage threshold charges" at their defaults and read what they say.
5. Decide the app names. Names are global: if `claimflow-demo-api` or `claimflow-demo-ui` is taken, change `app = ...` in both toml files **and** `API_URL` in `fly.ui.toml` (`tests/test_deployment_config.py` checks that they agree).

## 2. Validate the configuration (nothing is created by these commands)
```bash
fly config validate --config fly.api.toml
fly config validate --config fly.ui.toml
```
Both must print that the configuration is valid. If a flag or key is rejected, fix the file, re-run the tests (`python -m pytest -q tests/test_deployment_config.py`) and the gate script.

## 3. Deploy (to run after approval; run from the repository root, on the commit the gate passed on)
```bash
fly apps create claimflow-demo-api --org claimflow-demo
fly apps create claimflow-demo-ui  --org claimflow-demo
fly deploy --config fly.api.toml --ha=false --no-public-ips     # the private API: ONE machine, no public address
fly deploy --config fly.ui.toml  --ha=false                     # the public UI
```
`--ha=false` keeps each app to one machine (the API must never have two: each would hold its own claims). Confirm the exact flag names with `fly deploy --help`.
`[build] dockerfile` is relative to the app root and the build context defaults to the project root; the documentation I read did not say what `--config` does to the context, so check the first build log shows the whole repository.

## 4. Verify the deployment (every line must hold before the URL goes in the README)
```bash
fly ips list      -a claimflow-demo-api          # EMPTY: no public address
fly machine list  -a claimflow-demo-api          # exactly ONE machine
fly machine list  -a claimflow-demo-ui           # one machine (it may show as stopped when idle)
curl -sI  https://claimflow-demo-ui.fly.dev      # HTTP/2 200 over HTTPS
curl -sI  http://claimflow-demo-ui.fly.dev       # redirects to https
curl -m 5 https://claimflow-demo-api.fly.dev/health   # must FAIL (no such public service)
python tests/smoke/browser_check.py https://claimflow-demo-ui.fly.dev docs/media-deployed    # 15/15 in real Chrome
fly logs -a claimflow-demo-ui  --no-tail | head -50   # read them: no claim text, no session id
fly logs -a claimflow-demo-api --no-tail | head -50
```
Also check by hand: the six scenarios give the documented results; 11 claim submissions from one address inside a minute get HTTP 429 (this proves `Fly-Client-IP` reaches the API; if everybody shares one limit, the header is not arriving);
a claim disappears about 60 minutes after it was created; the banner is visible on a phone-sized window. **If any line fails, run the shutdown below and fix it before retrying.**
Record the date, commit SHA, URL and the results in [verification.md](verification.md) first; only then put the URL in the README, **labelled "scripted model"**.

## 5. Day-to-day
```bash
fly status -a claimflow-demo-ui ; fly status -a claimflow-demo-api
fly logs   -a claimflow-demo-ui
```
Check the billing page weekly for the first month. To update, re-run the gate, then `fly deploy` the same two commands. To roll back, redeploy the previous commit.
Re-run `scripts/predeploy_check.sh` monthly (new advisories appear) and whenever `requirements.lock` changes.

## 6. Shutdown procedures
| Situation | Commands |
|---|---|
| **Emergency stop** (abuse, unexpected cost, an advisory that now applies): stop the public side first | `fly scale count 0 -a claimflow-demo-ui` then `fly scale count 0 -a claimflow-demo-api`. Confirm with `fly status` that no machine is running |
| **Pause** (keep the apps, pay almost nothing) | the same commands; resume with `fly scale count 1 -a <app>` (API first) |
| **Retire permanently** | `fly apps destroy claimflow-demo-ui` and `fly apps destroy claimflow-demo-api` (each asks you to confirm), then check the dashboard shows **no machines, volumes or IP addresses**, delete the organisation (or remove the card), and replace the README link with a note that the demo is retired |
| **After any shutdown** | read the next invoice; stopped machines still bill their root disk ($0.15 per GB-month) until the app is destroyed |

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

**A card with its own spending limit is the only true ceiling** (see account setup). **Otherwise what bounds the cost is the configuration, not a Fly setting:** at most two small machines (`--ha=false`, no autoscaling; `auto_start` only restarts an existing machine), a hard limit of 40 connections on the UI,
512 MB per machine, and the app's own rate limits and claim caps. The one open-ended cost is outbound traffic ($0.02 per GB): a flood of downloads could cost money, and Fly gives no way to cap it.
**Kill switch:** `fly scale count 0 -a claimflow-demo-ui` (and the same for the API) stops all machines; `fly apps destroy <app>` removes an app. Set the spend alert to a small figure (for example $10) on day one.

## What this does not cover
No custom domain or certificate handling beyond Fly's default hostname; no uptime monitoring; no image or dependency re-scan schedule (see [security-and-scalability.md](security-and-scalability.md)); WebSocket behaviour through Fly's proxy was not confirmed in the documentation I read
(Streamlit needs WebSockets), so the browser check after deployment matters.
