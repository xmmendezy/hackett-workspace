---
name: git-sync-repos
description: Updates the base repos (the projects of the workspace, all or the ones you pick) so their local dev and production branches match origin/dev and origin/production — fast-forward only, never discards local commits. Base-repo maintenance; not tied to a ticket.
argument-hint: "[plan-only]"
disable-model-invocation: true
---

# git-sync-repos — sync the base repos with origin

Arguments: $ARGUMENTS

Keeps the **base repos** (the projects at the workspace root) up to date: it brings their local
`dev` and `production` branches to match `origin/dev` and `origin/production` respectively (**fast-forward only** —
never discards local commits). These two branches are the ONLY branches the main repos keep; ticket work lives in
worktrees (`.agents/tickets/<CODE>/code/<repo>/`).

This is base-repo maintenance, **NOT tied to any ticket** (no session-ticket lookup).

> **🌐 LANGUAGE: ALL generated content MUST be in ENGLISH** (the chat follows the user's language).

**🚩 PROHIBITED (always)**: NEVER `git push`. NEVER force-update a branch that has local commits (ahead/diverged) —
WARN instead. NEVER touch ticket branches or worktrees.

**⚠️ AUTHORIZED GIT (only inside this skill)**: when the user explicitly invokes this skill, the agent MAY run `fetch`,
fast-forward merges (`merge --ff-only`) and safe branch updates (`branch -f`, only after verifying fast-forward) —
LOCAL only. See `.agents/rules/git-branches.md`.

- **`plan-only`** in `$ARGUMENTS`: run only the `fetch` and the read-only comparisons (`rev-parse`, `merge-base
  --is-ancestor`) and report in the user's language what each branch would do; create/move/merge nothing.

---

## 0. Which repos

`python3 .agents/scripts/workspace.py list --present` (only projects on this machine). One project → use it, no question.
Several → `AskUserQuestion` (user's language, `multiSelect: true`): FIRST option "All", then one per project (more than 3:
group them or ask in the chat). A name in `$ARGUMENTS` (other than `plan-only`) selects that project with no question.
`plan-only` asks nothing: it covers all.

## 1. Fetch and update each base repo

For EACH selected repo:

1. **Fetch FIRST (MANDATORY)**:
   ```bash
   git -C <repo> fetch origin
   ```
   (on `Authentication failed` run `python3 .agents/scripts/azure-git-auth.py` and retry once).
2. Record the repo's currently checked-out branch:
   ```bash
   cur=$(git -C <repo> rev-parse --abbrev-ref HEAD)
   ```
3. For EACH branch `b` in `dev` and `production` (target = `origin/<b>`):

   - **Local branch missing** → create it from origin:
     ```bash
     git -C <repo> branch "<b>" "origin/<b>"
     ```
   - **Already equal** (`git -C <repo> rev-parse "<b>"` == `origin/<b>`) → up to date (no-op).
   - **Behind (fast-forward possible)** — verify ancestry FIRST:
     ```bash
     git -C <repo> merge-base --is-ancestor "<b>" "origin/<b>"   # exit 0 => ff is safe
     ```
     then update:
     ```bash
     # if "<b>" is the currently checked-out branch:
     git -C <repo> merge --ff-only "origin/<b>"
     # otherwise:
     git -C <repo> branch -f "<b>" "origin/<b>"
     ```
   - **Ahead / diverged** → **WARN and DO NOT touch** (`local <b> has commits not on origin/<b>`) — never discard local
     work. Report it.

## 2. Report (in the user's language)

- Per repo, per branch (`dev`, `production`): `created` / `up to date` / `fast-forwarded <old>..<new>` /
  `WARN ahead-diverged`.
- Confirm nothing was force-reset and no ticket worktree was touched.

# IMPORTANT
- Run inside the workspace root (`.agents/` lives there).
- Updates ONLY `dev` and `production` of the BASE repos — never ticket branches or worktrees.
- **Fast-forward only** — never discard local commits. If a branch is ahead/diverged, WARN.
- **NEVER `git push`** — pushing is the user's step.
- Branch/worktree model: see `.agents/rules/git-branches.md`.
- **Anti-Freeze**: run the commands synchronously. No background/polling with waits >10s.
