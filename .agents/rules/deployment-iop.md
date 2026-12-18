---
trigger: always_on
---

# Deployment Model — IOP (sandbox), dev, production

IOP is Hackett's infrastructure tool: it runs an **ephemeral, cloud-grade environment per user**
(not per branch/PR) from the AIX product's repositories, so a change can be tested in the cloud
**before** it reaches `dev`. The agent drives it through the **IOP MCP** — nothing else is needed.

Validated runbook: `.agents/docs/iop.md`.

## Environments

| Environment | Role | Who moves it |
|---|---|---|
| **IOP (sandbox)** | Testing: our branches on dev-based infra + the environment's own databases | Us (agent) |
| **`dev`** | **Our final step**: integration + regression QA. Only mergeable work lands here. | **Us** — PR `<type>/<CODE>` → `dev` |
| **`production`** | Release target: promoted from `dev` as a **release** (`release/<YYYY-MM-DD>`) | **Us** — PR `release/<YYYY-MM-DD>` → `production` |

> **We NEVER deploy to `production` directly** and never push `dev`/`production`: a release reaches
> production through the PR of the release branch (`/deploy-prod`), never by a direct push.

## The MCP (the only tool)

| Item | Value |
|---|---|
| Endpoint | `https://iop.utility.aix.thehackettgroup.com/mcp` (HTTP, OAuth) |
| Auth | OAuth 2.0 dynamic registration + PKCE, scope **`iop.deploy`** (authenticate with `/mcp` in Claude Code) |
| Network | `iop.utility…` resolves to `10.200.x.x` (company network) |
| Config | org-managed MCP `iop` |
| Identity | `whoami` → username + products |

## Product, profile and refs

- Product **`aix`**, profile **`core`** = 8 services: `web`, `api`, `os-xelerator-web`,
  `os-xelerator-api`, `aix-ai-api`, `aix-mcp`, `websockets`, `docws-collab`.
- `refs` is a **map repo → branch** for every repo of the profile. **Branch names only** — a SHA is
  rejected (`branch '<sha>' not found`).
- Our projects deploy from the **IOP integration branch** `iop/<username>`
  (`.agents/rules/git-branches.md`); the other five stay on `dev`.
- `per_user_build: true` for `web` and `os-xelerator-web`: their images bake `NEXT_PUBLIC_*` per
  user, so the tag is `iop-<user>-<sha>-<cfg8>`. Every other service uses a shared `iop-<sha>`
  image. **Never "standardize" the tags** — the tag describes the image's content.

## URLs — global per user, NOT per ticket

There is **one environment per user**, so the URLs are global and do **not** belong to a ticket:

- `https://<username>[-<service>].sandbox.aix.thehackettgroup.com`
- `web` (the one really QA'd) → `https://<username>.sandbox.aix.thehackettgroup.com`
- Stored in **`.agents/iop/env.json`** (product, profile, env, env_id, hosts, pins, last READY).
- `ticket.md` has **no** IOP URL field; `/ticket-write-comment` asks **which URL to include**
  (`web-ui` recommended, **`None`** always available).

### Current environment (per user)

The environment is per developer: its name is the IOP username (`<username>`), its namespace `aix-<username>` and its
branches `iop/<username>`. The concrete values (id, hosts, pins, last READY) live ONLY in the git-ignored
`.agents/iop/env.json`; if it is missing, `/deploy-iop` regenerates it from the IOP MCP (`whoami`, `env_get`).

| Service | URL pattern |
|---|---|
| **web** (recommended for QA) | `https://<username>.sandbox.aix.thehackettgroup.com` |
| api | `https://<username>-api.sandbox.aix.thehackettgroup.com` |
| aix-ai-api | `https://<username>-ai-api.sandbox.aix.thehackettgroup.com` |
| aix-mcp | `https://<username>-mcp.sandbox.aix.thehackettgroup.com` |
| os-xelerator-web | `https://<username>-os-studio.sandbox.aix.thehackettgroup.com` |
| os-xelerator-api | `https://<username>-os-studio-api.sandbox.aix.thehackettgroup.com` |
| docws-collab | `https://<username>-collab.sandbox.aix.thehackettgroup.com` |
| websockets | `https://<username>-ws.sandbox.aix.thehackettgroup.com` |

> The machine-readable state (hosts, pins, last READY) lives in `.agents/iop/env.json`; the
> IOP skills update it after every deploy.

## Deploy sequence (validated)

```
gates_check → env_deploy → deployment_wait → env_status → URLs
```

- **`gates_check` is the pre-flight**: it resolves the refs and returns `blocks`. **A block means do
  NOT deploy** — report it and stop (rollback/cleanup: `/deploy-iop-sync-from-dev`).
- `env_deploy` creates the environment on its first call; poll `deployment_wait` until `finished`;
  `env_status` shows pods/readiness; `env_get` gives the state and the monitor URL.
- Cold timings: Validate ~1.5 min · Build ~9 min · Databases ~3 min · Deploy ~6 min. Incremental
  redeploys with unchanged SHAs are fast.
- **One deploy at a time** — the environment is single-user; never queue two.

## Rules

- **IOP check**: before the first IOP network op, confirm IOP answers (`whoami` of the `iop` MCP). A failure is an IOP/MCP or company-network
  problem — STOP and report.
- **NEVER deploy to `production`.**
- **NEVER run DB migrations by hand** — see "Migrations".
- Deploying is a **verification step**: it never merges into `dev` and never opens a PR.
- Environments **sleep nightly** (~03:00 UTC) → `env_wake`; they **expire 14 days** after the last
  deploy. **An HTTP 503 with `desired: 0` means the environment is ASLEEP, not broken** — run
  ``/deploy-iop-status`` (it wakes it and reports every service).

## Migrations

IOP migrates the **base** environment nightly; **per-user branches never migrate**. The deployer
declares `migrate: {tool: alembic}` for `aix-ai-api`, `os-xelerator-api` and `xda-api`; a branch
whose Alembic revisions are missing from the shared schema is blocked by the `*-schema` gates (there
is nothing to run by hand).

| Repo | DB | Migrations |
|---|---|---|
| `app-api` | MongoDB (+ Postgres) | **None needed** — ad-hoc *resolution scripts* only when strictly necessary (`scripts/migrate-*.ts`), run deliberately. |
| `aix-ai-api` | Postgres | **Alembic** (`migrations/`) — revisions reach the shared schema via the base env; per-user branches never migrate. |
| `web-ui` | none | n/a |

## Known blockers

- **`NEXT_PUBLIC_MICROSITE_CENTER_PREVIEW_URL`** (`web-ui`): read by `web-ui@dev` and
  `web-ui@production`, but absent from the deployer's `web.build_args` / `accepted_unset` → every
  `web-ui@dev|production` deploy is **blocked at Validate**. Until the platform map is updated,
  `web-ui` deploys from a **pinned** ref (`.agents/iop/env.json` → `pins`). `gates_check` detects it
  before anything is queued.
