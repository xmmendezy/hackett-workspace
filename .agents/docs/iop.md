# IOP — Trial Runbook & Findings

Status: **validated** (2026-11-12). This file records what we proved end-to-end against the live
IOP MCP, so the skills (`deployment-iop.md`, `/deploy-iop`) can be built on facts instead of
assumptions.

> Source docs: the `IOP Knowledge Transfer` meeting (2026-11-02) and
> `IOP_Developer_Setup_Guide` (Oct 2026). The setup guide describes the *factory* flow (one repo);
> the **AIX product** is already onboarded on IOP and works with **per-repo refs** (this trial).

## 1. Access

| Item | Value |
|---|---|
| MCP | `https://iop.utility.aix.thehackettgroup.com/mcp` (HTTP, OAuth) |
| Auth | OAuth 2.0 dynamic client registration + PKCE; scope **`iop.deploy`** |
| Claude Code | org-managed MCP `iop` |
| Network | company network |
| Identity | `whoami` → username `<username>`, products `aix`, `eea`, `xms` |

First use per machine: `/mcp` → authenticate `iop` → browser → Entra sign-in.

## 2. Our environment

| Item | Value |
|---|---|
| Product | **`aix`** (entitled) |
| Profile | **`core`** = 8 services: web, api, os-xelerator-web, os-xelerator-api, aix-ai-api, aix-mcp, websockets, docws-collab |
| Environment | **`<username>`** (namespace `aix-<username>`) — **one per user** |
| DB mode | `own` (databases provisioned by IOP; `terraform_keys` like `DATABASE_URL`/`MONGO_URI` are injected) |
| URLs | `https://<username>[-<service>].sandbox.aix.thehackettgroup.com` |
| Lifecycle | sleeps nightly (~03:00 UTC) → `env_wake`; expires **14 days** after the last deploy |
| Monitoring | `env_get` → `monitor_url` (Grafana, per service too) |

`env_config`: `editable: false`, `platform: []`, `user: []` → **no manual secret step was needed**
for this environment.

## 3. Branch convention (decided)

**`iop/<username>`** — one branch with that name **in every repo**, created from `origin/dev`
with **no upstream**. It is the **IOP integration branch**: `/deploy-iop` merges the ticket's work
branch into it and deploys it. Same name across repos because `refs` are per repo.

Current SHAs after the trial:

| Repo | `iop/<username>` | Note |
|---|---|---|
| `web-ui` | `4be84ec3f` | ⚠️ **temporarily pinned** to the last `dev` commit without the blocked env var (see §6) |
| `app-api` | `a704f241c` | = `dev` |
| `aix-ai-api` | `81904cf3b` | = `dev` |

The other five services stay on `dev` (their repos are not ours).

## 4. The working sequence (validated)

```
iop_whoami
iop_products_list                         # aix is entitled; environment_id null before first deploy
iop_catalog_get(product="aix")            # services, repos, default_ref=dev, per_user_build, profiles
iop_gates_check(product="aix", profile="core", refs={...})   # PRE-FLIGHT — blocks = do not deploy
iop_env_deploy(product="aix", profile="core", refs={...})    # creates the env on first call
iop_deployment_wait(deployment_id, timeout_seconds=300)      # call repeatedly until finished
iop_env_status(env="aix")                 # pods: desired/ready/restarts + warning events
iop_env_get(env="aix")                    # state, refs, URLs, monitor_url, expiry
iop_env_wake(env="aix")                   # only if env_status shows desired: 0 (asleep)
iop_service_logs(env="aix", service=<key>)                   # when something is not healthy
```

`refs` example (8 repos of `core`):

```json
{"web-ui":"iop/<username>","app-api":"iop/<username>","aix-ai-api":"iop/<username>",
 "aix-mcp":"dev","websockets":"dev","docws-collab":"dev",
 "os-xelerator-web":"dev","os-aixelerator-studio":"dev"}
```

## 5. What the catalog says (facts worth keeping)

- `refs` are **branch names only** — a SHA is rejected (`branch '<sha>' not found`).
- `per_user_build: true` for **web** and **os-xelerator-web** → their images bake `NEXT_PUBLIC_*`
  per user, so the tag is `iop-<user>-<sha>-<cfg8>`. Everything else uses a shared `iop-<sha>`
  image. **Do not "standardize" the tags**: the tag describes the content.
- `build_services` in a deployment tells you what is rebuilt; unchanged SHAs are skipped.
  Incremental redeploys are fast (~2-3 min); a cold deploy is ~20 min.
- Secrets: `secret_keys` are resolved from the IOP Vault platform layer; `terraform_keys`
  (`DATABASE_URL`, `MONGO_URI`, …) are provisioned by IOP.
- `aix-ai-api` / `os-xelerator-api` / `xda-api` declare `migrate: {tool: alembic}`. Per-dev branches
  **never migrate**; the base environment migrates forward nightly.
- Two **known-risk warnings** are expected on every AIX deploy (they do not block):
  `app-api-shared-data-switches` (P-AIX-1) and `os-xelerator-web-parent-origins` (P-AIX-2).

## 6. Blocker found: `web-ui` `NEXT_PUBLIC_MICROSITE_CENTER_PREVIEW_URL`

`web-ui@dev` and `web-ui@production` read
`process.env.NEXT_PUBLIC_MICROSITE_CENTER_PREVIEW_URL` (in `src/config/micrositeCenter.ts` and
`src/config/micrositeCenter.server.ts`), but the deployer's map does not list it:

- rule: `products/aix/gates.json` → `web-ui-next-public-map` (`warn_only: false`)
- `allowed = services.json web.build_args ∪ accepted_unset` (`env/gates.py`)
- neither contains the variable → **block** at `Validate`, no build/deploy.

Evidence that it is **not caused by our skill**: the read came in with
`c0f6a47ea` (*"pushing new axel to mcp changes"*, merged as PR 8220) and it is present in both
`dev` and `production`. The gate rule predates it, so **any** deploy of `web-ui@dev|production`
is blocked until the map is updated.

**Fix (one line, platform side):** add `NEXT_PUBLIC_MICROSITE_CENTER_PREVIEW_URL` to
`next_public_map.accepted_unset` in `products/aix/gates.json` (the code already falls back when the
variable is unset). The repo we can read is `aix-iop-deployer` in `AIEXELERATOR V2 - CPMXPLR`, but
it is a **frozen mirror** (last commit 2026-10-22); the pipeline checks out the real
`iop-deployer@main`, which we do not have access to.

**Workaround used for the trial:** `web-ui` deployed from `iop/<username>` based on `4be84ec3f`
(the `dev` commit right before that merge). It is **147 commits behind** `dev` — valid to prove the
pipeline, **not** for testing current web-ui code.

## 7. Trial record

| # | Deployment | refs | Result | Notes |
|---|---|---|---|---|
| 1 | `b0a67336` | all `dev` | ❌ FAILED | Blocked by §6 at `Validate` (1.5 min) |
| 2 | `80621ba6` | web/app `iop/<username>` (web pinned) | ✅ **READY** | 20 min: Validate 1.5 · Build 9 · DBs 3 · Deploy 6; 8/8 ready |
| 3 | `8c1e0866` | + `aix-ai-api` on `iop/<username>` | ✅ **READY** | ~9 min: Validate 1.7 · Build 1.6 · DBs 1.2 · Deploy 3.6; only `os-xelerator-api` rebuilt (its `dev` moved) |

URLs verified: `web` → 307 (sign-in redirect), `api /health` → 200.

## 8. Pending / next

1. ✅ The contract is reflected in `deployment-iop.md`, `/deploy-iop`, `/deploy-iop-sync-from-dev`, `git-branches`,
   `quality-standards`, `/git-cleanup`, `/ticket-write-comment` and `templates/ticket.md`.
2. **URLs are global per user** (`.agents/iop/env.json` + the table in `deployment-iop.md`); a
   ticket has **no** IOP URL field. `/ticket-write-comment` asks which URL to include (`web-ui`
   recommended, **`None`** available).
3. **`/deploy-iop-sync-from-dev`** owns resets/rollbacks: RESET to `origin/dev`, or ROLLBACK to
   `last_ready.shas` keeping the projects in step. It is the only force-push path.
4. **§6 fix** — without it, `web-ui` cannot run current `dev` code in IOP.
5. Secrets: none needed so far; keep the Vault step only if `env_config` ever reports
   `user` variables.
