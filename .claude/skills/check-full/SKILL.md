---
name: check-full
description: Final pre-close gate for the adopted ticket — the fast `check` gate, then the web-ui production build (`next build`) and the app startup smoke (`app-smoke.py`) for every changed repo, serially. Run it right before commit / PR / handoff (and from plan-run / deploy-*), not on every iteration (that is `check`).
argument-hint: "[web-ui|app-api|aix-ai-api ...] [plan-only]"
---

# check-full — pre-close gate

Ticket resolved at load: !`python3 .agents/scripts/ticket-session.py get 2>/dev/null`
Arguments: $ARGUMENTS

Adds the production build and the startup smoke on top of the fast `check` gate. `check` (tsc + scoped
tests) is enough while iterating; THIS is the FINAL gate before a commit / PR / handoff, so a broken
build or an app that does not start is caught locally instead of in CI or IOP.

Rules that always apply:
- **Ticket**: use the one printed above; if empty, `Adopted ticket:` from the session context; if neither,
  ask with `AskUserQuestion` (list them with `python3 .agents/scripts/kdb.py list`). Never guess, never
  touch another ticket. Code lives ONLY in `.agents/tickets/<CODE>/code/<repo>/` (`WT`).
- **Language**: chat in the user's language; anything written to files in English.
- **PROHIBITED**: `git add`, `git commit`, `git push`, `git reset` — this skill only checks (and fixes
  code in the worktree when a check fails).
- **Heavy commands**: ONE at a time, synchronously, never two repos in parallel, always from the
  workspace root in the wrapped form `python3 .agents/scripts/safe-run.py --cwd "$WT" --timeout <s> -- <cmd>`.
  Read the last line `VERDICT=OK EXIT=<n>` (`EXIT≠0` = failed); `LOCK_BUSY` / `TEMP_ABORT` / `MEM_ABORT` /
  `TIMEOUT` / `INTERRUPTED` = STOP and report (no retry loops). Shell variables do not persist between Bash calls.
  Sub-agents never run them.
- **`EXIT=137` / `EXIT=134` = the command was KILLED** (137 = SIGKILL, usually the kernel OOM killer; 134 = abort,
  e.g. JS heap OOM) — even if the output says "Compiled successfully". It is a FAILURE: STOP the whole gate, run
  nothing after it (never the smoke on a failed build), report it and wait for the user (USER DECISION
  2026-12-15: an OOM-killed `next build` left orphan workers at 100% CPU and the next step piled on top).
- Never delete `.next` (Turbopack cache) or `tsconfig.tsbuildinfo` unless the build is genuinely broken
  (see §4). Never symlink `node_modules` outside the worktree and never "fix" it with `cp -al`.

## 1. Detect the repo(s) with changes

```bash
rtk git -C .agents/tickets/<CODE>/code/web-ui status --short      # and app-api, aix-ai-api (separate or chained: light)
```

Also count committed work on the branch (`git -C "$WT" diff --name-only "$(git -C "$WT" merge-base origin/dev HEAD)"`):
a repo is "changed" when it has uncommitted OR branch changes. If `$ARGUMENTS` names repos, restrict to
them. Several repos → finish one completely (gate + build + smoke) before starting the next.

**`plan-only`** in `$ARGUMENTS`: stop here and print, per changed repo, the exact commands (with `<CODE>`
resolved) you would run in §2–§3. Install nothing, run nothing heavy, edit nothing.

## 2. Full check per repo (serially)

### 2a. web-ui
1. **Fast gate**: follow `.claude/skills/check/SKILL.md` for web-ui (it syncs dependencies with
   `python3 .agents/scripts/workspace-setup-deps.py <CODE> web-ui` first — run alone — then tsc + related
   vitest). Fix what it reports before building.
2. **Only if the fast gate passes**, the production build (mirrors CI: Docker runs `npm run build` = `next build`):
   ```bash
   python3 .agents/scripts/safe-run.py --cwd .agents/tickets/<CODE>/code/web-ui --timeout 600 -- npx next build
   ```
   It catches what tsc cannot: Turbopack/RSC bundling, `"use client"` boundaries, dynamic imports,
   build-time font/CSS/image errors, `output: standalone`. Warm builds reuse `.next/cache`.

### 2b. app-api
The `check` gate already runs `npm run build` (nest): run `.claude/skills/check/SKILL.md` for app-api; no
extra build.

### 2c. aix-ai-api
The `check` gate (ruff + import check + scoped pytest) IS the full gate; no production build here.

## 3. App startup smoke (MANDATORY — build OK ≠ app starts)

After the gate (+ build) passes, for each changed repo, alone:

```bash
python3 .agents/scripts/safe-run.py --cwd .agents/tickets/<CODE>/code/<repo> --timeout 180 -- "$PWD/python3 .agents/scripts/app-smoke.py" <repo> --dir . --timeout 90
```

- `SMOKE=PASS`: the app binds its port / serves its route.
- `SMOKE=FAIL` (exit 3): a code/startup error (import, DI, syntax, missing build artifact) → **block**: fix
  it and re-run.
- `SMOKE=EXTERNAL` (exit 2): external infra/env unreachable (Mongo, Postgres, Redis, a secret) → report and
  continue, **unless** our change touches that area (then fix).
- The script kills the app afterwards; never leave a server running.

## 3.1 Pre-existing errors policy (read before fixing)

- A pre-existing error/warning in an **untouched** file is IGNORED — only if it does not affect our work and
  the smoke passes.
- If it **affects our work** or **prevents the app from starting**, FIX it (it becomes part of this change;
  mention it in the report / PR / comment). Never blanket-fix unrelated errors.

## 4. Known intermittent build flake (not a code bug)

`next build` can fail randomly with:
```
next/font/google queries have exactly one entry
Module not found: Can't resolve '@vercel/turbopack-next/internal/font/google/font'
```
Upstream Vercel/Next flake (vercel/next.js#99114: Google Fonts sometimes answers with extensionless URLs).
If this EXACT error appears: (1) retry the build once, same command; (2) if it persists, as a LAST RESORT
`rm -rf .agents/tickets/<CODE>/code/web-ui/.next` and rebuild (cold, much slower); (3) report it as the known
flake — never edit unrelated code or the build config for it. Any OTHER build error is a real failure.

## 5. Result

- Passed (gate + build + smoke) → say so.
- Failed → fix (in the worktree) and re-run the failing step; max 3 attempts. Still failing (and not the
  known flake) → report to the user with the exact errors.

## 6. Report (in the user's language)

Per repo: fast gate result, `next build` result (web-ui; or "known font flake after a retry"), smoke verdict
(`PASS` / `FAIL` / `EXTERNAL` + reason), pre-existing errors that were fixed. Note the remaining manual/visual
QA (vitest runs in a node env and does not cover components).
