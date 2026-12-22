---
name: deploy-iop
description: Send the adopted ticket to the IOP sandbox — push its work branches (repos WITH commits) to origin, merge them into the per-user IOP integration branches (iop/<username>), ask whether to also merge origin/dev first, run check-full, the MCP pre-flight gates, deploy the profile, comment on the ticket (follows ticket-write-comment) and set testing/qa when validatable. With `merge-only` it does everything EXCEPT the real deploy (§6). Never merges dev/production or opens a PR.
argument-hint: "[plan-only] [merge-only]"
disable-model-invocation: true
---

# deploy-iop — send a ticket to the IOP sandbox

Ticket resolved at load: !`python3 .agents/scripts/ticket-session.py get 2>/dev/null`
Arguments: $ARGUMENTS

Puts a ticket's code on the **IOP sandbox** — the environment used for manual QA **before** the PR to `dev`. It
**merges the ticket's work branch into the per-user IOP integration branch** (`iop/<username>`) per repo and deploys
that. It never merges into `dev`/`production` and never opens a PR. See `.agents/rules/deployment-iop.md` and
`.agents/docs/iop.md`.

> **One environment per user** → the branches and URLs are global (`.agents/iop/env.json`), not per ticket. Several
> tickets can be stacked in the same IOP branches.

Rules that always apply:
- **LANGUAGE**: chat in the user's language; ALL generated content (comments, files, `env.json`) in ENGLISH. NEVER Spanish in outputs.
- **PROHIBITED (always)**: NEVER deploy to `production`. NEVER merge/push `dev`/`production`. NEVER run DB migrations by
  hand. NEVER force-push `iop/<username>` here (that is `/deploy-iop-sync-from-dev`). NEVER leave a transient worktree
  behind.
- **AUTHORIZED GIT (only inside this skill)**: `fetch`, `worktree add/remove/prune` (transient), `merge`, `add`
  (resolved conflicts), `merge --continue`, **`push` of the work branch `<type>/<CODE>` (always, for every repo with
  commits)** and `push` of `iop/<username>`.
- **Ticket documents live in the knowledge DB**: read/write them ONLY with
  `python3 .agents/scripts/kdb.py get|put|rev|ls|sync-run <CODE> …`; never Read/Edit `.agents/tickets/**/*.md`. ClickUp
  only through `kdb.py sync-run` (never `ticket-sync.py` directly).
- **Heavy commands** (the `check-full` gate): orchestrator only, ONE at a time, wrapped in `python3 .agents/scripts/safe-run.py`
  from the workspace root (see `.claude/skills/check-full/SKILL.md`). Sub-agents never run them.
- **IOP MCP tools** are deferred: load them first with `ToolSearch` (`select:mcp__iop__whoami,mcp__iop__gates_check,mcp__iop__env_deploy,
  mcp__iop__deployment_wait,mcp__iop__deployment_get,mcp__iop__env_status,mcp__iop__env_get,mcp__iop__env_wake`).
- **Anti-Freeze**: run the commands synchronously. No background/polling with waits >10s. One deploy at a time — never
  queue two.
- **`merge-only`** in `$ARGUMENTS` (several tickets in flight: merge each one, deploy only once at the end): run EVERYTHING
  exactly as in a normal run — prerequisites, `origin/dev` question, merges, pushes of the work branch and of
  `iop/<username>`, `check-full`, `gates_check` (§5), validatability gate (§6.5), the comment (§7) and the status (§7.5) —
  EXCEPT §6: do NOT call `env_deploy`, `deployment_wait`, `env_wake` or any other call that deploys or wakes the
  environment, and do not touch `.agents/iop/env.json`. The report (§8) says that the IOP environment was NOT deployed
  and that the next `/deploy-iop` (without `merge-only`) deploys the union of every ticket merged so far. Combine with
  `plan-only` and `plan-only` wins.
- **`plan-only`** in `$ARGUMENTS`: do §1–§2 and the prerequisite checks read-only, then print per repo what would be
  pushed/merged and the refs map of §5; no question, no git mutation, no heavy command, no MCP call. Stop there.

**PREREQUISITES — the ONLY reasons a repo is SKIPPED/BLOCKED** (never skip a repo for any other reason):
1. **≥1 commit** — read the commit set from `python3 .agents/scripts/kdb.py get <CODE> commits.md` (a repo with
   `- No commits` is **SKIPPED** — nothing to merge).
2. **Worktree exists** at `.agents/tickets/<CODE>/code/<repo>/` (missing → the ticket has no worktree for that repo: it is
   not part of this ticket — leave it out; if it should be, `/ticket-add-project` adds it).
3. **Branch guard**: the ticket worktree is on `<type>/<CODE>` (`git -C <WT> rev-parse --abbrev-ref HEAD`; anything
   else → **ABORT**).
4. **Clean tree**: no uncommitted TRACKED changes (`git -C <WT> status --porcelain --untracked-files=no` non-empty →
   **ABORT** for that repo — run `/git-commit` first).

---

> **FAKE ticket guard.** If `python3 .agents/scripts/kdb.py state <CODE>` prints `fake`: do everything EXCEPT the ClickUp parts —
> skip the §7 comment chain and every `sync-run … set-status` (§6.5, §7.5); no `clickup-cli`. Say so in the report (§8).

## 1. Determine the ticket (session first)

- Use the ticket printed above; if empty, `Adopted ticket:` from the session context — ADOPT it silently, state it,
  continue.
- Neither → ask with `AskUserQuestion` (options from `python3 .agents/scripts/kdb.py list`); **never proceed without the
  ticket**; never `ticket-session.py set`.
- `python3 .agents/scripts/kdb.py ensure <CODE>` must succeed (else ABORT: `/ticket-create` first).
- Determine `<type>` (`fix` | `feat`) from the work branch.

## 2. Determine the repos WITH commits

- Read the commit set from `commits.md` (DB); keep ONLY repos with ≥1 commit.
- If NO repo has commits → **ABORT** (run `/git-commit` first).
- If no IOP branch exists yet for a repo (`.agents/iop/env.json` → `branches`), it is created from `origin/dev` in §4.

## 3. Ask: merge `origin/dev` too? (BEFORE the ticket merge)

> **This form belongs ONLY to `deploy-iop`.** `deploy-dev` never merges into the IOP branches and must never ask it.

Ask with `AskUserQuestion`:

> **Merge `origin/dev` into the IOP branches before the ticket merge?**
> - **Yes (Recommended)** — bring the IOP branches up to date with `dev`, then merge the ticket.
> - **No** — merge only the ticket on top of the current IOP branches.

Rules for the answer:
- **Yes** → §4 merges `origin/dev` first, for **every** repo being processed, **except** repos listed in
  `.agents/iop/env.json` → `pins` (their IOP branch is intentionally pinned; merging `dev` would reintroduce the
  pinned-out commit). Say which repos were skipped and why.
- **No** → §4 goes straight to the ticket merge.

## 4. Merge the ticket into the IOP branches (per repo with commits)

> **IOP check (MANDATORY — before the first network op)**: call `mcp__iop__whoami`. It answers → IOP is reachable,
> continue. It fails or the `iop` MCP is unavailable → **STOP** and report it (the VPN is always up in a Claude session,
> so a failure is an IOP/MCP problem, not something to fix here).

For EACH repo with commits, with `WT=".agents/iop/code/<repo>"` and `IOP="iop/<username>"` (`<username>` from
`python3 .agents/scripts/workspace.py identity get` (saved from the IOP `whoami`; if missing, call `whoami` and `identity set`), never typed by the user; `<repo>` = the main checkout at the workspace root). Shell variables do not persist
between Bash calls: set them in the same call that uses them.

1. **Fetch**: `git -C <repo> fetch origin`.
2. **Ensure the IOP branch exists locally** (tracking nothing):
   ```bash
   git -C <repo> show-ref --verify --quiet "refs/heads/$IOP" || git -C <repo> branch --no-track "$IOP" "origin/$IOP"
   ```
   If neither the local nor `origin/$IOP` exists → create it from `origin/dev`:
   `git -C <repo> branch --no-track "$IOP" origin/dev` (and it is pushed in item 7).
3. **Create the TRANSIENT worktree** on the IOP branch (the main repo is never switched):
   ```bash
   git -C <repo> worktree add "$PWD/$WT" "$IOP"
   ```
4. **Branch guard (MANDATORY)**: `git -C "$WT" rev-parse --abbrev-ref HEAD` **MUST** be `$IOP`. Anything else →
   **ABORT** (remove the worktree, report).
5. **Merge `origin/dev`** — ONLY if §3 answered "Yes" and the repo is not pinned:
   ```bash
   git -C "$WT" merge origin/dev
   ```
   Conflicts: preserve BOTH sides (the IOP history **and** `dev`), then `add` + `merge --continue`.
6. **Merge the ticket's work branch**:
   ```bash
   git -C "$WT" merge <type>/<CODE>
   ```
   Conflicts: keep the ticket's change **and** everything already in the IOP branch — never drop either side; `add` +
   `merge --continue`.
7. **Push the IOP branch** (never force here):
   ```bash
   git -C "$WT" push origin "$IOP"
   ```
8. **Remove the transient worktree** (always, even on failure):
   ```bash
   git -C <repo> worktree remove --force "$PWD/$WT"; git -C <repo> worktree prune
   ```

## 4b. Push the work branch to origin (MANDATORY — per repo with commits)

The IOP merge lives on `iop/<username>`, but the ticket's **work branch** must also be on `origin` (a branch that only
exists locally is invisible to the team, and the PR/deploy read from origin).

For EACH repo with commits:
```bash
git -C .agents/tickets/<CODE>/code/<repo> push -u origin <type>/<CODE>
```
- Pushes ONLY `<type>/<CODE>` → `origin/<type>/<CODE>` — NEVER `dev`/`production`.
- Subsequent runs: the same command updates `origin/<type>/<CODE>`.

## 4c. Validation gate — `check-full` (includes the app startup smoke)

Before deploying, follow `.claude/skills/check-full/SKILL.md` for EACH repo with commits (serialized): fast gate +
build + **app startup smoke** (`app-smoke.py`). A build that compiles but an app that does not start is NOT deployable.

- `SMOKE=FAIL` (code/startup error) → **ABORT that repo** (fix first).
- `SMOKE=EXTERNAL` (Mongo/Postgres/Redis/secret unreachable) → report it; do NOT block unless our change touches that
  area.
- Pre-existing errors: ignore unless they affect our work or prevent startup (see `check-full`).

## 5. Pre-flight — `gates_check` (MANDATORY)

Build the refs map for the profile (`core`): EVERY present project (`workspace.py list --present`) that has its `iop/<username>` branch on origin goes on
`iop/<username>` (the union of everything merged by all your tickets; it does not depend on this ticket alone); every other
repo of the profile stays on `dev` (read the current values from `.agents/iop/env.json` → `refs_template`; if the file is
missing, regenerate it from the IOP MCP first: `products_list` → `catalog_get`), and run:

```
mcp__iop__gates_check(product="aix", profile="core", refs={...})
```

- **`blocks: []`** → continue to §6.
- **Any block** → **STOP**: do NOT deploy. Report the exact message and recommend `/deploy-iop-sync-from-dev`
  (rollback or reset). A `block` is almost always an un-mapped dependency (see `.agents/rules/deployment-iop.md` → Known
  blockers).

## 6. Deploy (skipped with `merge-only`)

**`merge-only`**: skip this whole section (no MCP deploy call) and continue at §6.5.

```
mcp__iop__env_deploy(product="aix", profile="core", refs={...})
mcp__iop__deployment_wait(deployment_id=<id>, timeout_seconds=300)   # repeat until finished
mcp__iop__env_status(env="aix")                                      # pods / readiness
mcp__iop__env_get(env="aix")                                         # state, URLs, monitor_url
```

- If the environment is **asleep** (`env_get` → `desired: 0`, no pods; hosts return 503), wake it first:
  `mcp__iop__env_wake` + `mcp__iop__deployment_wait` (or run `/deploy-iop-status`).
- If the deployment ends **FAILED** → report the stage and the error; recommend `/deploy-iop-sync-from-dev` (rollback
  to the last viable point). Do not retry blindly.
- On **READY** → update `.agents/iop/env.json`: `hosts` (from `env_get`/deployment `hosts`) and `last_ready`
  (deployment id, refs, shas, finished_at).

## 6.5. Validatability gate (MANDATORY — before the comment and the status)

A deploy to the IOP does NOT mean the ticket can be validated. Before claiming the work is "available for testing"
(stage `verification`) or moving the ticket to `testing/qa`, decide whether the ticket can be exercised **end to end in
the IOP today**. Read `ticket.md`, `plan.md` (DB) and the linked tickets, and check for blockers:

- **Data dependency** — needs seeded / real / production data that does not exist in the IOP yet.
- **Config dependency** — needs an env var, feature flag, secret, webhook registration or external config not set in
  the IOP (e.g. a webhook secret, an AI/Salesforce import filter).
- **Ticket dependency** — depends on another ticket/feature not yet deployed or available (e.g. a prerequisite tenant,
  migration or master concept).
- **External dependency** — needs a third party, a business decision, or an account/permission we do not control.

Decision:
- **No blocker → VALIDATABLE.** Continue normally: §7 uses stage `verification` and the `Available for testing: iop`
  line; §7.5 sets `testing/qa`.
- **Any blocker → NOT validatable today.** Do NOT use `verification`, do NOT add `Available for testing`, and do NOT
  set `testing/qa`. Instead:
  1. Follow `ticket-write-comment` with stage **`progress`** and a "code done, waiting on <dependency>" framing (state
     what is done and what we are waiting for, no QA/testing language).
  2. Keep the status at `in progress` (if it was already `testing/qa`, move it back with
     `python3 .agents/scripts/kdb.py sync-run <CODE> set-status "in progress" --yes`).
  3. Name the blocker in the report and what turns it into validatable.

Never guess: if you cannot confirm a dependency is resolved, treat it as a blocker. A "waiting on X" note is always
acceptable; a false "available for testing" is not.

## 7. Comment (chained — ALWAYS)

Follow `.claude/skills/ticket-write-comment/SKILL.md` on the SAME ticket (already resolved). **Run it inline in THIS turn**: `Read` that SKILL.md and execute its steps yourself — NEVER via the `Skill` tool, and NEVER stop to tell the user to type it (see CLAUDE.md §5, "Chained skills").


- **If the validatability gate (6.5) PASSED:**
  - Pre-answer the **stage** as `verification`.
  - Choose the environment **`iop`** — `ticket-write-comment` asks **which URL** to include (`web-ui` recommended,
    **`None`** available).
  - **Framing**: available in the IOP sandbox for **MANUAL testing**, **NOT finished** — await feedback. The sandbox may
    contain other tickets (one environment per user).
- **If the validatability gate (6.5) found a blocker (NOT validatable):**
  - Pre-answer the **stage** as `progress` (NOT `verification`).
  - Do **NOT** choose a testing environment and do **NOT** add `Available for testing`.
  - **Framing**: the code changes are done (and deployed where applicable) and we are **waiting on <the dependency>**;
    state what is done and what is pending. No "available", "testable" or "QA".
- `ticket-write-comment` MUST store the comment AND its `## Work log` reference; **verify** with
  `python3 .agents/scripts/kdb.py get <CODE> ticket.md | grep -F "comments/<saved-name>.md"`.

## 7.5. Set the ticket status to TESTING/QA — ONLY if validatable

Set `testing/qa` **ONLY when the validatability gate (6.5) passed**. If there is a blocker, do NOT use `testing/qa`:
keep `in progress` (and move it back if it was already `testing/qa`), because the ticket cannot be tested yet.

```bash
python3 .agents/scripts/kdb.py sync-run <CODE> set-status "testing/qa" --yes
```

- This writes BOTH ClickUp and the stored ticket `Status` field (mapped to `in progress`).
- **NOT validatable:** `python3 .agents/scripts/kdb.py sync-run <CODE> set-status "in progress" --yes` (move it back) and
  report the blocker instead of claiming QA.
- If the write fails, report it but continue (the status is not blocking).

## 8. Report (in the user's language)

- Per repo: pushed `origin/<type>/<CODE>`, merged `origin/dev` (yes/no/pinned), merged `<type>/<CODE>`, pushed
  `origin/iop/<username>`.
- The deployment: id, final state, stage timings, `build_services` (with `merge-only`: "NOT deployed — merged into `iop/<username>` only; run `/deploy-iop` on the last ticket to deploy everything").
- The URLs (from `.agents/iop/env.json`) and the updated `last_ready`.
- If it stopped at §5: the block message + the `/deploy-iop-sync-from-dev` recommendation.
- Reminder: `/deploy-dev` creates and completes the PR to `dev`.

# IMPORTANT
- Run inside the workspace root (`.agents/` lives there).
- **Session ticket first**; `AskUserQuestion` is the fallback when none is bound.
- **The `origin/dev` merge is a form question** (§3) and happens **before** the ticket merge.
- **`iop/<username>` is shared across tickets** (one environment per user) — never reset it here; use
  `/deploy-iop-sync-from-dev` for resets/rollbacks.
- **Transient worktree**: created per operation, removed right after — never left behind.
- **The work branch is pushed too**: `origin/<type>/<CODE>` (always, for every repo with commits) — the IOP branch is
  `origin/iop/<username>`; both are pushed.
- **`gates_check` is a hard pre-flight**: a block means no deploy.
- **Validatability gate (6.5)**: never say "available for testing" nor set `testing/qa` when the ticket depends on data,
  config, another ticket or an external party that is not ready. State the code is done and what we are waiting on,
  and keep `in progress`.
- **NEVER** deploy to `production`; **NEVER** run migrations by hand.
- One deploy at a time — never queue two.
- **Anti-Freeze**: run the commands synchronously. No background/polling with waits >10s.
