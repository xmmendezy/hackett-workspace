---
name: plan-review
description: Review the adopted ticket's changes (work branch vs origin/dev) — is plan.md fulfilled 100%, is the code good, and are there errors/warnings caused by our changes (pre-existing ones are ignored). Outputs `✅ LGTM` or ranked findings; CRITICAL/WARNING reviews are saved in the ticket's DB record (reviews/<date>[-n].md). It is the final step of plan-run.
argument-hint: "[web-ui|app-api|aix-ai-api ...] [plan-only]"
model: claude-opus-5-5
effort: high
---

# plan-review — ticket change review

Ticket resolved at load: !`python3 .agents/scripts/ticket-session.py get 2>/dev/null`
Arguments: $ARGUMENTS

Answers three questions about the ticket's **changes**:
1. **Is `plan.md` fulfilled 100%?** Every plan item implemented (files, behaviour, design decisions,
   constraints); out of scope respected.
2. **Is the code good?** Security, bugs, performance, maintainability.
3. **Errors/warnings caused by our changes, or that affect the ticket?** ONLY those; pre-existing
   errors/warnings in untouched code are IGNORED.

Rules that always apply:
- **Language**: chat in the user's language; the review text and anything stored in ENGLISH.
- **PROHIBITED**: `git add`, `git commit`, `git push`, `git reset`.
- **Ticket documents live in the knowledge DB**: read/write them ONLY with
  `python3 .agents/scripts/kdb.py get|put|rev|ls <CODE> <name>`; never Read/Edit `.agents/tickets/**/*.md`.
- **Heavy commands** (tsc, build, ruff, eslint): only the orchestrator, one at a time, wrapped:
  `python3 .agents/scripts/safe-run.py --cwd "$WT" --timeout <s> -- <cmd>`; read `VERDICT=OK EXIT=<n>`;
  `LOCK_BUSY`/`TEMP_ABORT`/`MEM_ABORT`/`TIMEOUT` = stop and report.
- **IMAGES**: only their context text (`kdb.py get <CODE> assets/<file>.context.md`); never inspect raw
  images; an image without a context is ignored (never create one).
- **`plan-only`** in `$ARGUMENTS`: do §1–§3 and print the scope (repos, changed files, the plan items to
  check, the gate commands you would run), then stop: no heavy command, nothing stored.

## 1. Ticket

- Use the ticket printed above; if empty, `Adopted ticket:` from the session context; if neither, ask
  with `AskUserQuestion` (`python3 .agents/scripts/kdb.py list`; never guess; never `ticket-session.py set`).
- A `<CODE>` in `$ARGUMENTS` that differs from the bound ticket → STOP: open it with `aix <CODE>`.
- `python3 .agents/scripts/kdb.py ensure <CODE>` must succeed (else ABORT: `/ticket-create` first).

## 2. The contract

- `kdb.py get <CODE> ticket.md` and `kdb.py get <CODE> plan.md`. The plan is REQUIRED: none → ABORT and
  tell the user to run `/plan-analyze`.
- Note its "Files to modify", "Implementation details", "Design decisions", "Out of scope", "Verification".

## 3. The ticket's changes (the ONLY thing in scope)

For each repo the plan touches (or `$ARGUMENTS` names), `WT=.agents/tickets/<CODE>/code/<repo>`, diff
against the merge-base with `origin/dev` (committed + uncommitted):

```bash
WT=.agents/tickets/<CODE>/code/<repo>; git -C "$WT" diff --stat "$(git -C "$WT" merge-base origin/dev HEAD)"; git -C "$WT" ls-files --others --exclude-standard
WT=.agents/tickets/<CODE>/code/<repo>; git -C "$WT" diff "$(git -C "$WT" merge-base origin/dev HEAD)"     # the FULL diff: read it
```

Read the full diff, and read the untracked new files directly.

Untracked new files count as changes. Never review unrelated files or pre-existing code.

## 4. Plan fulfillment (100% — MANDATORY) and quality (you review it yourself, in this chat)

- **Plan fulfillment**: for EVERY item in `plan.md` — each file in "Files to modify", each behaviour in "Implementation
  details", each design decision — verify it IS implemented in the changes from §3.
  - Any plan item NOT fulfilled → `[CRITICAL] Plan not fulfilled: <item> — <what is missing>`.
  - Any plan "Out of scope" item that WAS touched → `[WARNING] Out of scope violated: <item>`.
- **Quality**: act as a **Principal Software Engineer and Security Architect**. Review ONLY the changes from §3, by priority:
  1. SECURITY: XSS (unescaped rendered inputs), injection (SQL/NoSQL), data leaks (logs/secrets), missing authz
     (RBAC / tenant isolation), unguarded routes.
  2. BUGS: null/undefined, logic errors, unhandled promises (`.unwrap()` without catch), race conditions (stale
     state, double submit), modal/state without reset on close.
  3. PERFORMANCE: unnecessary re-renders, N+1, heavy render computations, subscriptions without cleanup.
  4. MAINTAINABILITY: cognitive complexity, unclear naming, dead code, `as any` / `@ts-ignore`, avoidable duplication.

## 5. Errors/warnings gate (orchestrator, serial)

1. Deps first (a stale install gives FALSE `Cannot find module` / `TS2307` / `ModuleNotFoundError`), alone:
   `python3 .agents/scripts/workspace-setup-deps.py <CODE> <repo ...>`
2. Per repo, one at a time:
   - web-ui: `python3 .agents/scripts/safe-run.py --cwd .agents/tickets/<CODE>/code/web-ui --timeout 600 -- node node_modules/typescript/bin/tsc --noEmit`
   - app-api: `python3 .agents/scripts/safe-run.py --cwd .agents/tickets/<CODE>/code/app-api --timeout 420 -- rtk npm run build`
   - aix-ai-api: `python3 .agents/scripts/safe-run.py --cwd .agents/tickets/<CODE>/code/aix-ai-api --timeout 300 -- .venv/bin/python -m ruff check app/ tests/ scripts/`
3. Flag ONLY errors/warnings (a) in the changed files / caused by our changes, or (b) that affect the ticket's
   behaviour. IGNORE pre-existing errors in untouched code (known: `src/repositories/json/*`, `src/services/*`,
   `utils/mermaid*`, `utils/ai-insights.ts`, …) — do not report them, do not recommend fixing them.

## 6. Output

- Everything solid → output ONLY `✅ LGTM`. (`[SUGGESTION]`s are shown in chat only when there is no CRITICAL/WARNING to report, like the original.)
- Otherwise concise bullets `[CRITICAL]` / `[WARNING]` / `[SUGGESTION]` (focus on the WHY).
- **Recommend changing ONLY the relevant issues** (plan gaps + problems caused by / related to our changes). Never recommend fixing pre-existing issues.

## 7. Save (only with CRITICAL or WARNING findings; skipped in `plan-only`)

- Name: `reviews/<YYYY-MM-DD>.md`; if `kdb.py ls <CODE> --kind review` already lists it, `<date>-2.md`, `-3.md`, …
- Write the review (English) to
  `/tmp/aix-review-<CODE>.md`, then
  `python3 .agents/scripts/kdb.py put <CODE> reviews/<name> --file /tmp/aix-review-<CODE>.md --base-rev 0 --note "plan-review"`
  (exit 6 = the name was taken meanwhile → pick the next free one). Delete the temp file.
- `✅ LGTM` (or only SUGGESTIONs) → chat only, nothing stored.

## 8. Report (in the user's language)

The review (always, in chat; findings quoted in English) · the stored name (`/ticket-reviews --last` shows it) or
that it is LGTM and nothing was stored · reminder: `plan-run` runs this as its final step and iterates until `✅ LGTM`.
