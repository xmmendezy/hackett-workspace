---
name: git-sync-from-dev
description: Brings the latest origin/dev INTO a ticket's work branch (<type>/<CODE>) mid-development — merges dev inside the ticket's worktree and resolves conflicts so the ticket keeps building on up-to-date dev. PULL direction; NOT the step that opens the PR.
argument-hint: "[CODE] [plan-only]"
disable-model-invocation: true
---

# git-sync-from-dev — merge origin/dev INTO the ticket's work branch

Ticket resolved at load: !`python3 .agents/scripts/ticket-session.py get 2>/dev/null`
Arguments: $ARGUMENTS

Brings the latest `origin/dev` **INTO** a ticket's work branch (`<type>/<CODE>`) so the ticket keeps being built on
top of up-to-date `dev`. It merges `origin/dev` inside the ticket's worktree (`.agents/tickets/<CODE>/code/<repo>/`)
and resolves conflicts, preserving this ticket's work. This is the **PULL** direction (`dev` → our branch): run it any
time during development. It is **NOT** the step that sends our code to `dev` — that is `/deploy-dev`.

> **🎯 Target branch = the WORK branch (`<type>/<CODE>`).**

| Skill | Direction | When |
|---|---|---|
| **`/git-sync-from-dev`** (this) | `dev` → our branch | any time mid-development; keep working |
| `/deploy-iop` | our branch → IOP sandbox | before manual QA in the cloud |
| `/deploy-dev` | our branch → `dev` (PR) | right before the PR to `dev` |

Rules that always apply:
- **Language**: chat in the user's language; anything written (conflict notes, files) in ENGLISH.
- **PROHIBITED (always)**: NEVER `git push`. NEVER open/merge the PR to `dev`. NEVER touch the main repo checkout
  (`web-ui/`, `app-api/`, `aix-ai-api/` at the root).
- **AUTHORIZED GIT (only inside this skill)**: `fetch`, `merge`, `add` (for resolved conflicts) and `merge --continue`,
  always INSIDE the ticket's worktree.
- **Heavy commands** (the §4 verification): orchestrator only, ONE at a time, wrapped in `python3 .agents/scripts/safe-run.py`
  from the workspace root (see the `check` skill). Sub-agents never run them.
- **Anti-Freeze**: run the commands synchronously. No background/polling with waits >10s.
- A dismissed/skipped `AskUserQuestion` = STOP. Never guess.
- **`plan-only`** in `$ARGUMENTS`: do §1 and §2 reading only (ticket, worktrees, branches, tree state) and report in
  the user's language what would be merged; no question, no fetch, no merge, no heavy command. Stop there.

## 1. Determine the ticket (session memory first)

- Use the ticket printed above and state `Adopted ticket: <CODE>` — do NOT ask. If empty, use `Adopted ticket:` from
  the session context.
- If neither is available, the session does not know the ticket: ask with `AskUserQuestion` (suggest the existing
  tickets from `python3 .agents/scripts/kdb.py list --location open`; free text via "Other"); require confirmation and
  **wait for the answer — do NOT proceed until the ticket is explicitly confirmed**. Never call `ticket-session.py set`.
- A `<CODE>` in `$ARGUMENTS` that differs from the bound ticket → STOP: tell the user to open it with `aix <CODE>`.

## 2. Determine the repos to sync

- The repos to sync = the repos that have a ticket worktree at `.agents/tickets/<CODE>/code/<repo>/` (regardless of
  whether they have commits yet). For each (`web-ui`, `app-api`, `aix-ai-api`):
  ```bash
  git -C .agents/tickets/<CODE>/code/<repo> rev-parse --abbrev-ref HEAD
  ```
- A repo with NO worktree → SKIP it (nothing to sync there).
- Show the resulting list and **confirm with the user before proceeding** (`AskUserQuestion`: proceed / free text
  via "Other").

## 3. Merge dev into each worktree

For EACH repo to sync, one at a time:

1. **Branch guard (MANDATORY — abort on the wrong branch)**: the worktree MUST be checked out on the WORK branch
   `<type>/<CODE>`. Anything else (`dev`, `production`, a detached HEAD, …) → **ABORT** for this repo:
   ```bash
   git -C .agents/tickets/<CODE>/code/<repo> rev-parse --abbrev-ref HEAD   # MUST be <type>/<CODE>
   ```
2. **Fetch FIRST (MANDATORY)**:
   ```bash
   git -C <repo> fetch origin
   ```
   (`<repo>` = the main checkout at the workspace root.) On `Authentication failed` run
   `python3 .agents/scripts/azure-git-auth.py` (idempotent; procedure of `.agents/rules/git-branches.md`) and retry once.
3. **Clean-tree check (MANDATORY)** — a merge needs a clean working tree. Run
   `rtk proxy git -C .agents/tickets/<CODE>/code/<repo> status --porcelain` and look at the lines NOT starting with
   `??`: if the worktree has uncommitted TRACKED changes, **ABORT for this repo** and tell the user to commit first
   (`/git-commit`).
4. Merge the up-to-date dev INTO the WORK branch inside the worktree (no `checkout`; the worktree is already on it):
   ```bash
   git -C .agents/tickets/<CODE>/code/<repo> merge origin/dev
   ```
   - On conflict: **preserve OUR ticket's work while bringing in everything else from `dev`.** Understand both sides,
     combine them, never discard our work blindly, then
     `git -C .agents/tickets/<CODE>/code/<repo> add <resolved-files>` and
     `git -C .agents/tickets/<CODE>/code/<repo> merge --continue`.

## 4. Verify (scoped)

Re-run the fast gate in the affected repo(s) — follow `.claude/skills/check/SKILL.md` (scoped tests/typecheck) through
the wrapper `python3 .agents/scripts/safe-run.py --cwd .agents/tickets/<CODE>/code/<repo> -- <cmd>` (see
`.agents/rules/execution-limits.md`), serialized: one repo at a time, one heavy command at a time.

## 5. Report (in the user's language)

- Per repo: merged cleanly or with conflicts, and how each conflict was resolved (what we kept from our branch, what
  came from `dev`).
- Confirm the merge ran inside the ticket worktrees and the main repo checkout was never touched.
- Reminder: you can now **keep working** on the ticket, or `/deploy-iop` to test it in the cloud.

# IMPORTANT
- Run inside the workspace root (`.agents/` lives there).
- **This skill PULLS `dev` INTO the work branch — it is NOT the PR step.** Sending to `dev` is `/deploy-dev`.
- **Branch guard (MANDATORY)**: before merging, verify the worktree HEAD is `<type>/<CODE>`; ABORT on any other branch.
- **Ticket memory first**: the ticket printed at load comes BEFORE asking; the form is only the fallback.
- **ALWAYS `git -C <repo> fetch origin` FIRST** — merge only the freshly fetched `origin/dev`.
- Merge only INSIDE the ticket worktree — **NEVER touch the main repo checkout**.
- A clean tree is required — ABORT that repo if it has uncommitted tracked changes.
- Conflict resolution MUST keep OUR ticket's work intact.
- **NEVER `git push`** — this skill only pulls; `/deploy-dev` pushes and creates and completes the PR.
- Branch/worktree model: see `.agents/rules/git-branches.md`.
