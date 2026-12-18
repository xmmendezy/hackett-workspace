---
name: check
description: Fast quality gate for the adopted ticket's changed repo(s) — web-ui (tsc + related vitest), app-api (build + related jest + scoped eslint), aix-ai-api (ruff + scoped pytest) — fixing errors iteratively (max 3 attempts). Use while iterating and before commit/sync; for the final pre-close gate use check-full.
argument-hint: "[web-ui|app-api|aix-ai-api ...] [plan-only]"
---

# check — fast quality gate

Ticket resolved at load: !`python3 .agents/scripts/ticket-session.py get 2>/dev/null`
Arguments: $ARGUMENTS

Rules that always apply:
- **Ticket**: use the one printed above; if empty, use `Adopted ticket:` from the session context;
  if neither, ask the user with `AskUserQuestion`. Never guess, never touch another ticket. Ticket
  code lives ONLY in `.agents/tickets/<CODE>/code/<repo>/` (call it `WT`); main repos keep only
  `dev`/`production`.
- **Language**: chat in the user's language; anything you write to files in English.
- **Heavy commands** (build, tsc, tests, ruff, eslint): ONE at a time, never two repos in
  parallel, always from the workspace root in the wrapped form
  `python3 .agents/scripts/safe-run.py --cwd "$WT" --timeout <s> -- <cmd>`. The last output line is
  `VERDICT=OK EXIT=<n>`: `EXIT≠0` means the command FAILED; `LOCK_BUSY` / `TEMP_ABORT` /
  `MEM_ABORT` / `TIMEOUT` mean STOP and report to the user (no retry loops). Run synchronously, no
  background/polling.
- Shell variables do not persist between Bash calls: compute `WT`, `CHANGED`, … in the SAME call
  that uses them.
- **Never** run a full test suite (`npm test`, `npm run test`, `vitest`/`jest` without a file
  filter, full `pytest`). If no spec covers the change, skip the tests and say so.
- **Never** run `npm run lint` repo-wide in app-api: it is DESTRUCTIVE (`--fix` strips existing
  type assertions and reformats ~200 unrelated files). Lint only the files changed by the task.
- Never delete `tsconfig.tsbuildinfo` (incremental cache) or `.next` (Turbopack cache) unless the
  build is genuinely broken. Each worktree needs its own REAL `node_modules` (never a symlink
  outside the worktree).

## 1. Detect the repo(s) with changes

```bash
rtk git -C .agents/tickets/<CODE>/code/web-ui status --short      # and/or app-api, aix-ai-api
```

A repo is "changed" when its `git status` is non-empty OR the branch already carries committed work:
`git -C "$WT" diff --name-only "$(git -C "$WT" merge-base origin/dev HEAD)"` lists `.ts`/`.tsx` (web-ui, app-api) or
`.py` (aix-ai-api) files (committed work counts: `check-full` and the flow after `git-commit` rely on it).
Run the checks only for repos with such changes. If `$ARGUMENTS` names repos, restrict to them. Nothing to check → say so and
stop. Several repos → finish one completely before the next.

**If `$ARGUMENTS` contains `plan-only`**: stop after this step and print, per repo with changes, the
exact commands (with `<CODE>` and paths resolved) you would run in steps 2 and 3. Install nothing,
run no heavy command, edit nothing.

## 2. Dependencies (MANDATORY, before any check)

A worktree whose `node_modules`/`.venv` do not match its lockfile fails with misleading errors
(`Cannot find module`, `TS2307`, `ModuleNotFoundError`). Sync first (idempotent, heavy, takes the
global lock itself — run it once, alone):

```bash
python3 .agents/scripts/workspace-setup-deps.py <CODE> <repo ...>
```

## 3. Run the checks (serially)

### web-ui
```bash
WT=.agents/tickets/<CODE>/code/web-ui; CHANGED=$(git -C "$WT" diff --name-only --diff-filter=ACMR "$(git -C "$WT" merge-base origin/dev HEAD)" | grep -E '\.(ts|tsx)$'); python3 .agents/scripts/safe-run.py --cwd "$WT" --timeout 600 -- node node_modules/typescript/bin/tsc --noEmit
WT=.agents/tickets/<CODE>/code/web-ui; python3 .agents/scripts/safe-run.py --cwd "$WT" --timeout 600 -- npm run lint
WT=.agents/tickets/<CODE>/code/web-ui; CHANGED=$(git -C "$WT" diff --name-only --diff-filter=ACMR "$(git -C "$WT" merge-base origin/dev HEAD)" | grep -E '\.(ts|tsx)$'); python3 .agents/scripts/safe-run.py --cwd "$WT" --timeout 600 -- npx vitest related $CHANGED
```
(Three separate Bash calls.) The typecheck ALWAYS uses the project's OWN TypeScript (`node node_modules/typescript/bin/tsc`);
NEVER `rtk tsc`, `npx tsc` or a bare `tsc` (they resolve a newer global compiler: a false `TS5108` error and nothing is
checked — the hook denies `rtk tsc`). `vitest related` and `eslint` stay raw on purpose (`rtk vitest` would turn `related`
into a file filter).
`tsc` has PRE-EXISTING errors in legacy files (`src/repositories/json/*`,
`src/services/*`, `utils/mermaid*`, `utils/ai-insights.ts`, …): the check PASSES when the files
MODIFIED by this task have zero errors; do not fix the others here. `npm run lint` is non-functional in web-ui (Next.js 16 removed `next lint`, no eslint dep): run it like the original and IGNORE its exit code; `tsc` is the gate. `vitest related` runs only the specs touching the changed files; empty `$CHANGED` → skip
tests and say so. The vitest suite does not cover components: UI verification is manual.

### app-api
```bash
WT=.agents/tickets/<CODE>/code/app-api; python3 .agents/scripts/safe-run.py --cwd "$WT" --timeout 420 -- rtk npm run build
WT=.agents/tickets/<CODE>/code/app-api; CHANGED=$(git -C "$WT" diff --name-only --diff-filter=ACMR "$(git -C "$WT" merge-base origin/dev HEAD)" | grep -E '\.tsx?$'); python3 .agents/scripts/safe-run.py --cwd "$WT" --timeout 600 -- rtk jest --findRelatedTests $CHANGED --runInBand
WT=.agents/tickets/<CODE>/code/app-api; FILES=$( { git -C "$WT" diff --name-only; git -C "$WT" diff --cached --name-only; } | sort -u | grep -E '\.(ts|tsx)$' ); python3 .agents/scripts/safe-run.py --cwd "$WT" --timeout 300 -- npx eslint $FILES --fix
```
(Three separate Bash calls.) Empty `$CHANGED` / `$FILES` → skip that command and say so. After `eslint --fix`, review the resulting
diff before it is committed.

### aix-ai-api
```bash
WT=.agents/tickets/<CODE>/code/aix-ai-api; python3 .agents/scripts/safe-run.py --cwd "$WT" --timeout 300 -- .venv/bin/python -m ruff check app/ tests/ scripts/
WT=.agents/tickets/<CODE>/code/aix-ai-api; (cd "$WT" && .venv/bin/python -c "from main import api; print('All dependencies OK!')")
WT=.agents/tickets/<CODE>/code/aix-ai-api; python3 .agents/scripts/safe-run.py --cwd "$WT" --timeout 300 -- .venv/bin/python -m pytest tests/path/to/changed_test.py
```
(Separate Bash calls.) pytest has NO auto-related flag: map each changed `*.py` to its test
file(s) under `tests/` and run ONLY those; if nothing covers the change, skip tests and say so.

## 4. Result

- **All passed** → say so.
- **Failed** → analyze the specific errors (types, lint, tests), open and fix the affected files,
  re-run the failing check; repeat until clean (max 3 attempts). Still failing → report to the
  user with the exact errors.

## Pre-existing errors policy (read before fixing)

- A pre-existing error in an **untouched** file is IGNORED, but only if it does not affect our
  work and does not prevent the app from starting.
- If it **affects our work** or **prevents the app from starting**, FIX it (it becomes part of this
  change). Do not blanket-fix unrelated errors.
- The **startup smoke** is NOT part of this fast gate; it runs in `check-full`.
