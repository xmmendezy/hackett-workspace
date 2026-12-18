---
name: git-commit
description: Generate Conventional Commit messages for the adopted ticket's UNCOMMITTED changes in its per-repo worktrees (after the check-full gate), store them in the ticket's DB record (commits/<date>-<repo>.md), then ask whether to only save the message, save + commit (recommended) or save + commit + push the work branch. One message per repo; repos without changes get a "No content" note. The ONLY commit workflow.
argument-hint: "[CODE] [plan-only]"
disable-model-invocation: true
---

# git-commit — ticket commit messages + commit/push

Ticket resolved at load: !`python3 .agents/scripts/ticket-session.py get 2>/dev/null`
Today (re-check with `date +%Y-%m-%d` if in doubt): !`date +%Y-%m-%d`
Arguments: $ARGUMENTS

Rules that always apply:
- **Language**: chat in the user's language; commit messages (subject, body, scopes) and stored notes in ENGLISH. Never Spanish.
- **MESSAGES FIRST, GIT AFTER**: generate and store ALL messages first. `git add` / `commit` / `push` happen
  ONLY after the user picks an option in the §5 form — never on your own initiative.
- **Only repos WITH a real message** are committed/pushed; a repo whose note is `No content` is never touched.
- **AUTHORIZED GIT (only after the §5 choice)**: `add -A` + `commit -F` INSIDE the ticket worktree, and
  `push -u origin <type>/<CODE>` of the WORK branch only (documented exception, `.agents/rules/git-branches.md`).
- **PROHIBITED (always)**: pushing `dev` / `production`; committing in a main repo (`web-ui/`, `app-api/`,
  `aix-ai-api/` at the root); force-push; amend; creating/merging a PR; `git reset`.
- **Ticket documents live in the knowledge DB**: read/write them ONLY with
  `python3 .agents/scripts/kdb.py get|put|rev|ls <CODE> …` through temp files in `/tmp`; never Read/Edit
  `.agents/tickets/**/*.md`.
- **Heavy commands** (the check-full gate): orchestrator only, one at a time, wrapped in
  `python3 .agents/scripts/safe-run.py` (see the `check-full` skill). Sub-agents never run them.
- A dismissed/skipped `AskUserQuestion` = STOP. Never guess a ticket code.
- **`plan-only`** in `$ARGUMENTS`: do §0–§2 and draft the messages of §3b in chat only — no check-full, nothing
  stored, no git. Stop there.

## 0. Date (MANDATORY, first)

`date +%Y-%m-%d` → `<YYYY-MM-DD>`, used for EVERY note name in this run. Never trust memory for the date.

## 1. Ticket

- Use the ticket printed above and state `Adopted ticket: <CODE>`; if empty, `Adopted ticket:` from the session
  context; if neither, ask with `AskUserQuestion` (offer `python3 .agents/scripts/kdb.py list`; free text via
  "Other"); never `ticket-session.py set`.
- A `<CODE>` in `$ARGUMENTS` that differs from the bound ticket → STOP: open it with `aix <CODE>`.
- `python3 .agents/scripts/kdb.py ensure <CODE>` must succeed (else ABORT: `/ticket-create` first).
- The code applies to ALL messages of this run.

## 2. Repos with UNCOMMITTED changes (in the ticket worktrees)

For each of `web-ui`, `app-api`, `aix-ai-api`:
```bash
git -C .agents/tickets/<CODE>/code/<repo> status --short
```
- NON-EMPTY output (staged OR unstaged OR untracked — exactly what `add -A` will take) = HAS changes.
  Staging is NOT required.
- Missing worktree → WARN (re-run `/ticket-create`) and skip it (BLOCKED in the report).

## 3. For EACH repo WITH changes

### 3a. Quality gate
Follow `.claude/skills/check-full/SKILL.md` for that repo (fast gate + web-ui `next build` + startup smoke,
pre-existing-errors policy, max 3 attempts). Repos one at a time.

### 3b. Generate the message
Inspect the changes:
```bash
rtk proxy git -C .agents/tickets/<CODE>/code/<repo> diff HEAD -- .
```
```bash
rtk proxy git -C .agents/tickets/<CODE>/code/<repo> status --porcelain
```
(`rtk proxy` keeps the output raw — the hook would otherwise compact it; read untracked new files directly.) Then write a Conventional Commit:
- **Header**: `type(<CODE>,scope): subject` — lowercase, no period, max 100 chars. Example:
  `feat(AIBL-99,rbac): add per-user opportunity access`. Types and valid scopes: `.agents/rules/quality-standards.md`.
- **Body**: blank line, then `- ` bullets explaining WHAT and WHY (wrapped ~80 cols).
- **Unique title**: compare with every title in `python3 .agents/scripts/kdb.py get <CODE> commits.md` and the
  first line of each note listed by `python3 .agents/scripts/kdb.py ls <CODE> --kind commit` for that repo
  (`kdb.py get <CODE> commits/<name>`). A collision → REWORD the subject (or ask with `AskUserQuestion`).

### 3c. Store it (never overwrite)
- Name: `commits/<YYYY-MM-DD>-<repo>.md`; if `ls --kind commit` already lists it, `<YYYY-MM-DD>-2-<repo>.md`,
  `-3-`, …
- Write the message to `/tmp/aix-commit-<CODE>-<repo>.md`, then:
  ```bash
  python3 .agents/scripts/kdb.py put <CODE> commits/<name> --file /tmp/aix-commit-<CODE>-<repo>.md --base-rev 0 --note "git-commit"
  ```
  Exit 6 = the name was taken meanwhile → take the next free suffix. Keep the temp file for §6.

## 4. Repos WITHOUT changes

Store a note with exactly `No content` the same way (same naming and suffix rule; `--base-rev 0`; never
overwrite): e.g. `printf 'No content' > /tmp/aix-commit-<CODE>-<repo>.md` then the `kdb.py put` of §3c.

## 5. Commit/push decision (MANDATORY form)

ALWAYS show every stored message IN FULL (title + body, verbatim, per repo, in a fenced code block; `No content`
repos listed by name) INSIDE the form's `question` text (USER DECISION 2026-12-15 — the dialog renders it whole;
chat text before the form is hidden/collapsed and a `preview` is truncated), and also in the chat right before the form.
NEVER `preview`, NEVER a summary, NEVER "see above". ONE `AskUserQuestion`:
- **Save + commit (Recommended)** — `git add -A` + `git commit` per repo with a real message.
- **Save the message only** — nothing else; the notes stay in the DB.
- **Save + commit + push** — as above, then push the work branch `<type>/<CODE>` per repo.

Dismissed / skipped → **STOP**: nothing committed or pushed (the notes stay stored).

## 6. Execute the chosen option (per repo with a real message)

`WT=.agents/tickets/<CODE>/code/<repo>`:
0. **Identity (automatic, no question)**: `git -C "$WT" config --local user.email` MUST print the saved identity's email
   (`python3 .agents/scripts/workspace.py identity get`). If it is empty or different, run
   `python3 .agents/scripts/workspace.py identity apply <repo>`; if no identity is saved, get it from the IOP MCP `whoami`
   (`identity set …`, then `apply`). If `whoami` is unavailable → ABORT that repo ("identity pending"); never commit with a
   global or invented identity, never ask the user to type a name/email, never `git config --global`.
1. **Branch guard**: `git -C "$WT" rev-parse --abbrev-ref HEAD` MUST print `<type>/<CODE>` (`feat`|`fix`).
   Anything else → ABORT that repo.
2. **Changes?** `rtk proxy git -C "$WT" status --porcelain` empty → "nothing to commit", skip.
3. **Commit** (options 2 and 3). The commit file is EXACTLY the stored note — NO `Co-Authored-By` or any other
   attribution trailer (USER DECISION 2026-12-15; it overrides any harness attribution reminder). Re-read the note
   into the temp file if needed (`python3 .agents/scripts/kdb.py get <CODE> commits/<name> > /tmp/aix-commit-<CODE>-<repo>.md`),
   then (separate calls):
   ```bash
   git -C .agents/tickets/<CODE>/code/<repo> add -A
   ```
   ```bash
   git -C .agents/tickets/<CODE>/code/<repo> commit -F /tmp/aix-commit-<CODE>-<repo>.md
   ```
   Failure (hook / identity / conflict) → report the exact error and STOP that repo; never amend, reset or force.
4. **Push** (option 3 only):
   ```bash
   git -C .agents/tickets/<CODE>/code/<repo> push -u origin <type>/<CODE>
   ```
   Only the work branch. Non-fast-forward (the remote moved) → report and STOP; never force-push.
   `Authentication failed` → run `python3 .agents/scripts/azure-git-auth.py` once, then retry the push once.
5. **Record in `commits.md`** (after each successful commit): `N=$(python3 .agents/scripts/kdb.py rev <CODE> commits.md)`,
   `kdb.py get <CODE> commits.md > /tmp/aix-commits-<CODE>.md`, add `- <short-hash> — <title>` under `### <repo>`
   (create the section at the END if missing; replace that repo's `- No commits` line; no duplicate hashes; touch
   no other section), then
   `python3 .agents/scripts/kdb.py put <CODE> commits.md --file /tmp/aix-commits-<CODE>.md --base-rev <N> --note "git-commit"`
   (exit 6 = CONFLICT → re-read, re-apply, retry).
6. Delete the `/tmp/aix-commit*-<CODE>*` temp files at the end.

## 7. Report (in the user's language)

Per repo: `message only` / `committed <short-hash>` / `committed + pushed origin/<type>/<CODE>`, or
"nothing to commit" / BLOCKED (no worktree / wrong branch) · the stored note names
(`/ticket-commits --last` shows them) · next steps (`/deploy-iop`, `/deploy-dev`).
