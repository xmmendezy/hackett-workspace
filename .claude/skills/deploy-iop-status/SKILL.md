---
name: deploy-iop-status
description: Checks the health of the per-user IOP environment — wakes it automatically when it is asleep, reports every service (desired/ready/restarts/pods), diagnoses failures (logs, probes, scheduling, databases) and proposes the fix. Read-only except for the wake.
argument-hint: "[plan-only]"
disable-model-invocation: true
---

# deploy-iop-status — health of the IOP environment

Arguments: $ARGUMENTS

Verifies how the user's IOP environment is doing: **wakes it if it is asleep**, reports per-service health and — when
something is wrong — explains the cause and proposes the fix. See `.agents/rules/deployment-iop.md` and
`.agents/docs/iop.md`.

**Not tied to a ticket** (the environment is per user). It never changes code, branches or the deployment: the only
action it performs is `env_wake`.

> **🌐 LANGUAGE: ALL generated content MUST be in ENGLISH** (the chat follows the user's language).

**🚩 PROHIBITED (always)**: NEVER deploy, NEVER merge/push, NEVER reset/rollback (that is `/deploy-iop-sync-from-dev`),
NEVER run migrations, NEVER touch `production`.

**⚠️ AUTHORIZED MCP (only inside this skill)**: `whoami`, `env_get`, `env_status`, `env_databases`, `service_logs`,
`deployments_list`, `env_wake` and `deployment_wait` (plus `catalog_get`, which §4 item 2 reads). The IOP MCP tools are
deferred: load them first with `ToolSearch`
(`select:mcp__iop__whoami,mcp__iop__env_get,mcp__iop__env_status,mcp__iop__env_databases,mcp__iop__service_logs,mcp__iop__deployments_list,mcp__iop__env_wake,mcp__iop__deployment_wait,mcp__iop__catalog_get`).

- **`plan-only`** in `$ARGUMENTS`: report in the user's language what the check would do; make no MCP call (not even the wake).

---

## 1. IOP check (replaces the old VPN pre-flight)

The VPN is always up in a Claude session, so there is no VPN step. Call `mcp__iop__whoami`: it answers → IOP is
reachable, continue to §2. It fails or the `iop` MCP is unavailable → **STOP** and report it (nothing else can be
checked).

## 2. Read the environment state

```
mcp__iop__env_get(env="aix")       # state, current_refs, next_sleep_at, expires_at, monitor_url
mcp__iop__env_status(env="aix")    # per service: desired/ready/available, pods, warnings
```

Interpretation:

| Signal | Meaning |
|---|---|
| `desired: 0`, no pods, `state: READY` | **ASLEEP** (nightly scale-to-zero) — NOT broken |
| `desired > 0` with `ready < desired` | Degraded / starting / crash-looping |
| `restarts > 0` + `last_termination_reason` | Crashing — read the logs |
| `next_sleep_at` near | It will sleep at that time |
| `expires_at` near | It will be destroyed — warn the user (every deploy resets the clock) |

**HTTP 503 on a host is expected while the environment is asleep.**

## 3. If ASLEEP → wake it (automatic)

```
mcp__iop__env_wake(env="aix")
mcp__iop__deployment_wait(deployment_id=<id>, timeout_seconds=180)   # repeat until finished
mcp__iop__env_status(env="aix")                                      # confirm desired == ready
```

Report "was asleep → woken" and how long it took. Do **not** redeploy for a sleeping environment.

## 4. Diagnose anything still unhealthy

For each service with `ready < desired`, `restarts > 0`, or warning events:

1. **Logs** — `mcp__iop__service_logs(env="aix", service=<key>)`; if the pod crashed, repeat with `previous=true` (the
   crashed container's log).
2. **Probe warnings** — "Probe terminated redirects" / "connection refused" after startup: compare the service's
   `health` and `port` in the catalog (`catalog_get`) with what the container serves.
3. **Scheduling** — "Insufficient cpu/memory" / "untolerated taint": platform capacity, not our code; report the exact
   message.
4. **Databases** — `mcp__iop__env_databases(env="aix")`: mode, migration heads, last refresh.
5. **Deployment history** — `mcp__iop__deployments_list(env="aix", limit=5)`: was the last deploy READY?

## 5. Report (ALWAYS)

The report block is in English (an artifact); the surrounding chat follows the user's language.

```
IOP status — <env> (<product>/<profile>)
- State: READY | ASLEEP -> WOKEN | DEGRADED | FAILED
- Sleep: next <ts> · Expires: <ts>
- Services: <n>/<m> ready
| service | desired | ready | restarts | status |
...
- Findings (if any):
  - <service>: <cause> (evidence: <log line / event>)
  - Proposal: <code fix / redeploy / /deploy-iop-sync-from-dev rollback / platform>
- Next action: <one line>
```

- Everything healthy → one line and stop.
- Anything unhealthy → include the **cause** and a **concrete proposal**; do NOT apply a rollback here (that is
  `/deploy-iop-sync-from-dev`).
- Include the monitor URL(s) from `env_get`/`env_status` so the user can see history.

# IMPORTANT
- Run inside the workspace root; the environment is per user (no ticket needed).
- **503 + `desired: 0` = asleep**, not broken → `env_wake`, then re-check.
- **Read-only except the wake** — no deploy, no branch changes, no rollback.
- **NEVER touch `production`.**
- **Anti-Freeze**: run the commands synchronously; poll `deployment_wait` instead of looping with waits >10s.
