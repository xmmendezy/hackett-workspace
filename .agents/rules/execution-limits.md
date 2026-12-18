---
trigger: always_on
---

# Execution Limits — Global lock + serialize heavy commands (every project)

## 🚩 RULE: Heavy commands run ONLY through the wrapper

Heavy commands on this machine have overheated and **SHUT THE PC DOWN**. Every heavy command
(test suite, build, repo-wide typecheck/lint) MUST run through
`python3 .agents/scripts/safe-run.py`, invoked **from the workspace root** (the directory that contains
`.agents/`). The wrapper (a) takes a **GLOBAL machine-wide lock** so only one heavy command runs at
a time, and (b) kills the WHOLE process group if the CPU crosses a temperature ceiling, memory runs
out, or a timeout elapses.

```bash
# run from the workspace root, target the repo/worktree with --cwd:
python3 .agents/scripts/safe-run.py [--cwd DIR] [--max-temp 80] [--timeout 600] [--min-mem 500] [--wait S] [--status] -- <command...>
```

- Verdict line (last stdout line): `VERDICT=OK EXIT=<code>` | `VERDICT=TEMP_ABORT <mC>` |
  `VERDICT=MEM_ABORT <MB>` | `VERDICT=TIMEOUT <s>` | `VERDICT=LOCK_BUSY holder=<id>` |
  `VERDICT=BAD_CWD <dir>` (wrapper exit codes 0 / 2 / 96 / 97 / 98 / 99).
- Output goes to BOTH stdout and `/tmp/aix/safe-run.log` (tee).
- Defaults: 80 °C CPU ceiling, 600 s timeout, 500 MB free-memory floor, 3 s sampling, lock = fail
  fast (`--wait S` to wait up to S seconds for the lock instead).
- If it returns an ABORT: **STOP** — the machine is under stress; do not retry blindly. Report it.
- Linux-only; with no CPU sensor, the timeout + memory guards still apply.

```bash
(cd /aix-root && python3 .agents/scripts/safe-run.py --cwd web-ui     --timeout 600 -- npx next build)
(cd /aix-root && python3 .agents/scripts/safe-run.py --cwd app-api    --timeout 420 -- npm run build)
(cd /aix-root && python3 .agents/scripts/safe-run.py --cwd aix-ai-api --timeout 300 -- .venv/bin/python -m pytest tests/…)
```

## 🔒 RULE: The lock is GLOBAL and enforced (do not bypass)

- One lock for the WHOLE machine: `/tmp/aix/heavy.lock` (override with `SAFE_RUN_LOCK`).
  It is a `flock`, so it is **atomic** and the kernel releases it automatically if the process dies
  (crash / thermal abort / `kill -9`) — a stale lock can never wedge you.
- If the lock is busy, the wrapper prints `VERDICT=LOCK_BUSY holder=<id>` and exits 96. **Do not
  retry in a loop**: report it and let the user decide when to continue.
- `--status` prints the current holder without running anything.
- **Enforcement (non-negotiable)**: the PreToolUse hook `.agents/scripts/heavy-guard.py` rewrites any
  heavy Bash command that is not already routed through `safe-run.py` so it goes through the wrapper;
  the `permissions.deny` rules in `.claude/settings.json` are the fail-closed backstop. This is why an unwrapped heavy command cannot run — do NOT try to
  defeat it.

## 🚩 RULE: ONE heavy command at a time

Heavy commands are extremely resource-demanding. Running two or more concurrently — across
sub-agents/tasks, or across the repos — has hung/crashed the machine (a full reboot was required
once). The global lock now enforces this, but the discipline still applies. The projects are listed in `workspace.json`.

**Authoritative heavy-command list** (all of these MUST go through the wrapper):
- `npm run build`, `nest build`, `next build`
- repo-wide `npx tsc --noEmit` / repo-wide `eslint`
- `npm run test`, `npm test`, `vitest`, `jest` (any run counts as heavy)
- `pytest` (including scoped runs), repo-wide `python -m ruff check`
- **dependency installs**: `npm ci`, `npm install`, `pnpm install`, `corepack pnpm install`,
  `uv pip install` — run them ONLY through `python3 .agents/scripts/workspace-setup-deps.py` (it takes the
  global lock itself), one at a time, never in parallel
- `docker build`

## 🚩 RULE: Test scope — run ONLY the specs that cover the change

A FULL test run (`npm test`, `npm run test`, `vitest` / `jest` with no path filter) has hung the
machine **even when run alone** (full reboot required). It is NEVER a routine check. Run only the
specs that exercise the files changed by the task — the runners **select them automatically**:

1. Derive the changed source files (vs the branch base), inside the ticket worktree:
   ```bash
   WT=.agents/tickets/<CODE>/code/<repo>
   CHANGED=$(git -C "$WT" diff --name-only --diff-filter=ACMR "$(git -C "$WT" merge-base origin/dev HEAD)" | grep -E '\.(ts|tsx)$')
   ```
2. Run ONLY the related specs, single-process, via the wrapper:
   ```bash
   # web-ui (vitest) — vitest selects the specs RELATED to the changed files (new specs included)
   python3 .agents/scripts/safe-run.py --cwd "$WT" -- npx vitest related $CHANGED

   # app-api (jest) — jest selects the specs related to the changed files
   python3 .agents/scripts/safe-run.py --cwd "$WT" -- npx jest --findRelatedTests $CHANGED --runInBand

   # aix-ai-api (pytest) — NO auto-related flag: map each changed *.py to its test file(s) manually
   python3 .agents/scripts/safe-run.py --cwd "$WT" -- pytest tests/path/to/test_x.py
   ```

If NO spec covers the changed files (empty selection), do NOT fall back to the full suite — rely on
the build/typecheck and state it in the report. Never run `npm test` / `npm run test` repo-wide
unless the user EXPLICITLY asks for it.

## Rules for orchestrators (run-plan, check, review-work, any delegation)

1. **Sub-agents MUST NOT run heavy commands.** Their job is to implement/edit and report. They may
   use lightweight, incremental checks only (e.g. `lsp_diagnostics`, `git status`).
2. The **ORCHESTRATOR runs heavy verification itself, SYNCHRONOUSLY and STRICTLY SEQUENTIALLY**
   through `python3 .agents/scripts/safe-run.py`: finish one heavy command before starting the next. Never
   two at once. Stop and report if the wrapper returns a TEMP/MEM/TIMEOUT abort.
3. **NEVER dispatch two sub-agents/tasks in parallel when either will run a test/build** — even if
   they touch different repos. Serialize those units.
4. When multiple repos have changes (web-ui, app-api, aix-ai-api), run **one repo's
   full check, then the next** — never interleaved/concurrently.
5. Prefer the lightest sufficient check first (targeted `lsp_diagnostics` / typecheck on the
   changed files) and reserve `build` for the final gate. Tests are ALWAYS scoped to the affected
   specs (see "Test scope" above) — never the full suite.
6. **One heavy command per invocation.** Even a scoped `jest`/`vitest` run counts as heavy: do not
   chain it with a build, and do not start it while another heavy command may still be alive.

## Required clause for any sub-agent prompt

Any delegation that could tempt the agent to run tests/builds MUST include:

> 🚩 PERFORMANCE CONSTRAINT: DO NOT run tests/builds/tsc (heavy). Use only lightweight/incremental
> checks (`lsp_diagnostics`). Report the exact commands the orchestrator should run; the
> orchestrator runs them SERIALLY and through `python3 .agents/scripts/safe-run.py` (heavy commands are
> auto-routed through the wrapper by the `heavy-guard.py` hook, which enforces a global lock).

## Skill integration

- `/plan-run` step 5: sub-agents edit only; step 6: the orchestrator runs the plan's verification
  serially through `python3 .agents/scripts/safe-run.py`.
- `/check` / `/check-full`: the heavy checks run **one at a time**, never concurrently with
  another agent/task or another repo (web-ui, app-api, aix-ai-api), and always via the wrapper.
- **Check-scope policy**: `sync-*` runs the FAST `/check` (scoped — types + affected tests);
  `send-*` runs the FULL `check-full.md` (build gate) before pushing to a shared branch / generating
  the PR. Keep the heavy build OUT of the routine `sync-*`.
