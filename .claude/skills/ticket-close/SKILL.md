---
name: ticket-close
description: Closes a ticket by verifying its work branch is on origin (the record), removing its per-repo git worktrees (.agents/tickets/<CODE>/code/<repo>), clearing the session memory, and moving its folder to .agents/tickets/closed/<CODE> (the DB record follows). Branches are kept.
argument-hint: "[CODE] [plan-only]"
disable-model-invocation: true
---

# ticket-close — archive a finished ticket

Ticket resolved at load: !`python3 .agents/scripts/ticket-session.py get 2>/dev/null`
Arguments: $ARGUMENTS

Archives a finished ticket: verifies the work branch is on origin, removes the ticket's git worktrees (one per repo at
`.agents/tickets/<CODE>/code/<repo>/`), prunes the worktree bookkeeping in each repo, clears the session memory, and
moves the whole ticket folder (`.agents/tickets/<CODE>/`) into the closed archive (`.agents/tickets/closed/<CODE>/`).
The working copy is REMOVED — the ticket only remains in the archive (and in the knowledge DB, which keeps every
document and revision), and its BRANCHES ARE KEPT.

> **🌐 LANGUAGE: ALL generated content MUST be in ENGLISH** (the chat follows the user's language).

**🚩 PROHIBITED (always)**: NEVER run `git add`, `git commit`, `git reset` or `git clean -fdx` — `git clean -fdx`
DESTROYS uncommitted work. Branches are NEVER deleted here (branch cleanup belongs to `/git-cleanup` / the user). This
skill performs **NO push** — the work branch is pushed by `/deploy-iop` / `/deploy-dev`. It never changes ClickUp.

**⚠️ AUTHORIZED GIT (only inside this skill)**: when the user explicitly invokes this skill, the agent MAY run —
`worktree remove --force` and `worktree prune`. This is the documented exception in `.agents/rules/git-branches.md`.

- **`plan-only`** in `$ARGUMENTS`: do §1–§4 reading only (ticket, worktrees, uncommitted tracked changes, remote
  branches) and report in the user's language what closing would do and what would block it; remove nothing, move nothing.

---

## 1. Determine the ticket (session memory first)

- Use the ticket printed above and state `Adopted ticket: <CODE>` — do NOT ask. If empty, use `Adopted ticket:` from
  the session context. (Chained from `/ticket-scan`, the code the scan reported is the ticket.)
- If neither is available, the session does not know the ticket — ask with `AskUserQuestion`:
  - List existing tickets: `python3 .agents/scripts/kdb.py list --location open`.
  - **If exactly ONE ticket exists**: offer it as the suggested option, but ALWAYS ask to confirm (they may want a
    different one or create a new one).
  - **If multiple or none exist**: ask the user for the ticket code (free text).
  - **Wait for the user's answer. Do NOT proceed until the ticket is explicitly confirmed.**
  - Never call `ticket-session.py set`; keep the ticket in the conversation.
- A `<CODE>` in `$ARGUMENTS` that differs from the bound ticket → STOP: tell the user to open it with `aix <CODE>`
  (not applicable when chained from `/ticket-scan`).

## 2. Verify the folder exists

```bash
ls -d .agents/tickets/<CODE>
```

- If the folder does NOT exist: **ABORT** and report it.
- Then `python3 .agents/scripts/kdb.py ensure <CODE>` (the archive step in §8 needs the ticket in the DB; a ticket
  already in the DB is fine). If it fails: relay the error and **ABORT** (nothing has been removed yet).

## 3. Check each worktree for uncommitted TRACKED changes

For each repo worktree present (`.agents/tickets/<CODE>/code/<repo>/`):

```bash
rtk proxy git -C .agents/tickets/<CODE>/code/<repo> status --porcelain
```

Look only at the lines NOT starting with `??` (the original filtered them with `grep -v '^??'`).

- **Untracked files (`??`) are ignored** — they are disposable build/cache output.
- If there are lines NOT starting with `??`, the worktree has uncommitted TRACKED changes: **REFUSE to close** — STOP and
  report the repo and files. Only proceed if the user EXPLICITLY confirms via `AskUserQuestion` that they want to
  discard that work, and warn that the removal destroys it permanently.
- If every worktree is clean (or has only untracked files): proceed.

## 4. Verify the work branch is on origin (record)

The ticket's WORK branch `<type>/<CODE>` is pushed by `/deploy-iop` / `/deploy-dev`. Verify it exists on origin as the
record:

For EACH repo with a worktree (skip repos without a worktree):
```bash
git -C <repo> ls-remote --heads origin <type>/<CODE>
```
- **Found** → OK (the record exists).
- **Empty** → **WARN** (the branch was never sent): recommend running `/deploy-iop` or `/deploy-dev` before closing.
  Do NOT push here — this skill performs no push.

## 5. Remove only the known heavy dirs inside each worktree

For each worktree, delete ONLY these known heavy/generated dirs (they are never worth archiving and make the removal
slow):

```bash
rm -rf .agents/tickets/<CODE>/code/<repo>/node_modules \
       .agents/tickets/<CODE>/code/<repo>/.next \
       .agents/tickets/<CODE>/code/<repo>/dist \
       .agents/tickets/<CODE>/code/<repo>/build \
       .agents/tickets/<CODE>/code/<repo>/.venv \
       .agents/tickets/<CODE>/code/<repo>/__pycache__ \
       .agents/tickets/<CODE>/code/<repo>/coverage
```

**NEVER run `git clean -fdx`** (or any `git clean`): it destroys uncommitted work. ONLY the seven known dirs above are
removed — nothing else.

## 6. Remove the worktrees and prune

For EACH present project (`python3 .agents/scripts/workspace.py list --present`) — attempt the removal even if you think there is no
worktree (if there is none, the command just errors — ignore it):

```bash
git -C <repo> worktree remove --force "$PWD/.agents/tickets/<CODE>/code/<repo>" 2>/dev/null || true
git -C <repo> worktree prune
```

- `--force` is required because the worktree may still contain untracked build output.
- **Branches are KEPT** — never delete `<type>/<CODE>` here.

**Then remove the leftover `code/` parent dir** — git deletes the worktree dir but leaves an empty `code/`, which would
otherwise be archived with the ticket:
```bash
rm -rf .agents/tickets/<CODE>/code
```

**VERIFY (MANDATORY)** — nothing may remain:
```bash
for r in $(python3 .agents/scripts/workspace.py list --present | python3 -c "import json,sys;print(*[p['path'] for p in json.load(sys.stdin)['projects']])"); do git -C "$r" worktree list | grep -F "<CODE>/code/"; done
[ -e .agents/tickets/<CODE>/code ] && echo "CODE DIR STILL EXISTS"
```
Both must be EMPTY. If a worktree is still listed → the removal failed: fix it (`worktree remove --force` + `prune`)
before archiving.

## 7. Clear the session memory

```bash
python3 .agents/scripts/ticket-session.py clear <CODE>
```

Run this BEFORE moving the folder — a `.session` file (if any) lives inside `.agents/tickets/<CODE>/`. (Claude sessions
bind through `AIX_TICKET`, so normally there is nothing to clear.)

## 8. Move (archive) — the working copy is REMOVED

```bash
python3 .agents/scripts/kdb.py close <CODE>
```

This is the `mkdir -p .agents/tickets/closed` + `mv .agents/tickets/<CODE> .agents/tickets/closed/<CODE>` of the
original, plus the DB bookkeeping the move needs (the ticket's location and its attachment paths now point to
`closed/`; a backup is taken first; on any error the folder is moved back). It prints `CLOSED <CODE>`. The documents
and their revision history stay in the DB.

## 9. Report (in the user's language)

Notify the user:
- The archived folder path: `.agents/tickets/closed/<CODE>/`.
- Per repo: worktree removed + pruned (or "no worktree present").
- Session memory cleared for `<CODE>`.
- Which artifacts were present (`kdb.py ls <CODE>`: ticket, plan, comments, commits, pr, assets…).
- **Branches were KEPT** (`<type>/<CODE>`) — deleting them is `/git-cleanup` / the user's step.
- Per repo: whether the work branch exists on `origin/<type>/<CODE>` (record).
- Reminder: this skill performs NO push and does NOT change ClickUp.

# IMPORTANT
- Run inside the workspace root (`.agents/` lives there).
- **Ticket memory first**: the ticket printed at load comes BEFORE asking; the form is only the FALLBACK.
- **The fallback question is asked with `AskUserQuestion`, and the user answers there. If the form cannot render, ask
  in plain chat text and wait for a typed answer — NEVER answer yourself.**
- **There is NO default ticket: if no ticket is bound AND the user dismisses or skips the question, STOP and re-ask.
  Never proceed with guesses.**
- If the ticket folder does not exist: ABORT.
- **Uncommitted TRACKED changes in a worktree → REFUSE to close**; proceed only with the user's explicit confirmation
  (the removal destroys that work). Untracked (`??`) files alone do not block the close.
- **NEVER `git clean -fdx`** — remove ONLY the seven known heavy dirs (`node_modules`, `.next`, `dist`, `build`,
  `.venv`, `__pycache__`, `coverage`).
- **Branches are NEVER deleted** — `<type>/<CODE>` stays; branch cleanup belongs to `/git-cleanup` / the user.
- **NO push**: the work branch is pushed by `/deploy-iop` / `/deploy-dev`. The PR to `dev` is created and completed by
  `/deploy-dev`. `production` is NEVER reached from a ticket — only through a release (`/deploy-prod`).
- Clear the session (`ticket-session.py clear <CODE>`) BEFORE moving the folder.
- Worktree/branch model: see `.agents/rules/git-branches.md`.
- **Anti-Freeze**: run the commands synchronously. No background/polling with waits >10s.
