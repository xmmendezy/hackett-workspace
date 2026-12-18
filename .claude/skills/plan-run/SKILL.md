---
name: plan-run
description: Execute the adopted ticket's implementation plan (plan.md in the ticket's DB record) by delegating each unit to implementer sub-agents in the ticket worktrees, then verify serially (plan verification + check-full) and finish with plan-review until ✅ LGTM. Always sets the ClickUp status to in progress (running it is the authorization). Never commits.
argument-hint: "[CODE] [plan-only]"
model: claude-opus-5-5
effort: high
disable-model-invocation: true
---

# plan-run — execute a ticket's plan

Ticket resolved at load: !`python3 .agents/scripts/ticket-session.py get 2>/dev/null`
Arguments: $ARGUMENTS

Executes the ticket's plan by DELEGATING implementation units to sub-agents, following the workspace rules
(`CLAUDE.md`, `.agents/rules/*`) and each affected repo's own configs. You orchestrate, decompose and
verify; you do not write the code yourself.

Rules that always apply:
- **Language**: chat in the user's language; code, comments, stored documents in ENGLISH.
- **PROHIBITED**: `git add`, `git commit`, `git push`, `git reset` (and any other git mutation) unless the
  user explicitly asks. Committing is a separate step (`/git-commit`).
- **Ticket documents live in the knowledge DB**: read/write them ONLY with
  `python3 .agents/scripts/kdb.py get|put|rev|ls|browse|sync-run <CODE> …`; never Read/Edit
  `.agents/tickets/**/*.md`. ClickUp only through `kdb.py sync-run` (never `ticket-sync.py` directly).
- **Code** is edited ONLY in the ticket worktrees `.agents/tickets/<CODE>/code/<repo>/`.
- **Heavy commands** (builds, tsc, tests, lint, installs): ONLY the orchestrator, ONE at a time, synchronously,
  from the workspace root, wrapped: `python3 .agents/scripts/safe-run.py --cwd "$WT" --timeout <s> -- <cmd>`; read the
  last line `VERDICT=OK EXIT=<n>` (`EXIT≠0` = failed; `LOCK_BUSY` / `TEMP_ABORT` / `MEM_ABORT` / `TIMEOUT` =
  stop and report). Never two at once, never one per repo in parallel. Sub-agents never run them (the hook
  denies it). No background jobs / polling waits.
- **IMAGES**: only their context text (`kdb.py get <CODE> assets/<file>.context.md`); never inspect raw images;
  an image without a context is ignored (never create one).
- Never answer a question yourself; a dismissed/skipped `AskUserQuestion` (ticket choice) = STOP.
- **`plan-only`** in `$ARGUMENTS`: do §1–§4 read-only (no ClickUp write), then print the decomposition (units,
  files, agent per unit, order) and the exact verification commands; dispatch nothing, edit nothing, run no
  heavy command. Stop there.

## 1. Ticket

- Use the ticket printed above; if empty, `Adopted ticket:` from the session context; if neither, ask with
  `AskUserQuestion` (`python3 .agents/scripts/kdb.py list`; wait for an explicit answer; never guess; never
  `ticket-session.py set`).
- A `<CODE>` in `$ARGUMENTS` that differs from the bound ticket → STOP: open it with `aix <CODE>`.
- `python3 .agents/scripts/kdb.py ensure <CODE>` must succeed (else ABORT: `/ticket-create` first).

## 2. The plan is REQUIRED

`python3 .agents/scripts/kdb.py rev <CODE> plan.md` → `0` means no plan → ABORT and tell the user to run
`/plan-analyze`. This skill never implements without a plan.

## 2.5 Work branch (MANDATORY, before touching code)

For EVERY repo the plan touches:
```bash
git -C .agents/tickets/<CODE>/code/<repo> rev-parse --abbrev-ref HEAD
```
It must print the ticket's work branch `<type>/<CODE>` (`feat` | `fix`). Worktree missing or on another branch
→ ABORT, name the repo, and tell the user to fix it with `/ticket-create`. NEVER implement on the wrong branch.

## 2.6 Mark the ticket as in progress (ALWAYS, no question, once)

`plan-run` is the implementation phase: it also moves the ticket BACK from `testing/qa` after a failed QA (a new
fix cycle) or from any other status. Typing `/plan-run` IS the user's authorization for this write — do NOT ask.
Skipped only in `plan-only`.
```bash
python3 .agents/scripts/kdb.py sync-run <CODE> set-status "in progress" --yes
```
- No `--if-status` guard: the implementation IS in progress, so the transition always applies. It updates
  ClickUp and the stored ticket Status.
- A failure (auth/network; exit 3 → relay the `clickup-cli setup` instruction) is reported; CONTINUE (not blocking).
- Once per run, not on every verification loop.

## 3. Grounded start — rules, ticket, plan

1. Read `CLAUDE.md` and ALL files in `.agents/rules/`.
2. `kdb.py get <CODE> ticket.md` and the FULL `kdb.py get <CODE> plan.md` (objective, findings, design
   decisions, files to modify, implementation details, verification, out of scope).
3. Identify the affected repo(s) and their worktrees.

## 4. Each affected repo's own configs

In each worktree, read whichever exist (skip silently otherwise, never invent paths): `CLAUDE.md`, `AGENTS.md`,
`.cursorrules`, `.cursor/*`, `*.mdc`, `.claude/rules/**`, `.claude/commands/**`, `.cursor/skills/**`.
(app-api's `CLAUDE.md` is the backend reference; aix-ai-api keeps its conventions in `.claude/rules/` and
`.cursor/skills/`.) `copilot/` manifests are deploy configs, not coding rules — ignore them.

## 5. Decompose and delegate

1. Split the plan's "Files to modify" / "Implementation details" into atomic units (one per file or per
   independent piece of work). Same-file edits and named dependencies are serialized; everything else runs in
   parallel (several `Agent` calls in ONE message).
2. Agent per unit: `subagent_type: implementer` (Sonnet 5.5, can edit, no heavy commands, no git mutations).
   For a hard, cross-cutting unit pass `model: opus` ONLY if it resolves to Opus 5.5 here — otherwise keep
   `implementer` and split the unit further (aliases may resolve to blocked models).
3. Each prompt MUST include: the goal; the exact files/dirs in scope, under the ticket worktree (never the
   main repos); the plan's constraints (design decisions, out of scope, ~250 LOC ceiling, no `as any` /
   `@ts-ignore` / `# noqa` / `// eslint-disable`); the relevant conventions from §4 pasted in; the
   PERFORMANCE CONSTRAINT (`.agents/rules/execution-limits.md`: it must NOT run tests/builds/tsc — it edits and
   reports, the orchestrator verifies); the manual-QA channel from the plan's Verification section; the
   explicit scope boundary (what NOT to touch).
4. NEVER implement yourself — delegate; your job is orchestration, decomposition and QC. This holds for EVERY
   fix, including one-line ones that the check or review loop asks for: send them to the `implementer` agent.

## 6. Verify (orchestrator, serially)

0. Deps first, alone: `python3 .agents/scripts/workspace-setup-deps.py <CODE> <repo ...>` — a stale install gives
   false errors.
1. Per unit: collect the agent's report and verify it: read the actual diff (`git -C "$WT" diff -- <files>`), run the unit's verification
   commands and use the Manual-QA channel.
2. After all units land: run the plan's OWN Verification section (types/compilation, manual QA per affected URL, permissions,
   regression), command by command (wrapped, one at a time).
3. `/check-full` for the affected repo(s): follow `.claude/skills/check-full/SKILL.md` (fast gate + web-ui
   `next build` + startup smoke; one repo completely before the next).
4. A unit fails → send it back to the SAME agent with the exact failure (`SendMessage` to its id) — do not
   re-implement it yourself.

## 7. Review (final step — ALWAYS)

Follow `.claude/skills/plan-review/SKILL.md` (plan fulfilled 100% + code quality + errors caused by our changes;
pre-existing issues ignored). It stores CRITICAL/WARNING reviews in the DB (`reviews/<date>[-n].md`).
- `✅ LGTM` → done, go to §8.
- `[CRITICAL]` / `[WARNING]` → loop the relevant unit back to §5–§6, then review again. Iterate until LGTM or
  the user explicitly accepts the remainder.

## 8. Report (in the user's language)

Files changed per unit (with their verification result) · the plan's verification + `check-full` results (build,
smoke verdict) · the review verdict (and stored review name if any) · whether the ClickUp status changed ·
pending manual QA steps (from the plan) · next steps (`/git-commit`, `/deploy-iop`). Propose a commit message
ONLY if the user asks.
