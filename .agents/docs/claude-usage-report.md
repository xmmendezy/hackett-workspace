# Claude usage / spend report — procedure

Purpose: decide with data which model and which skill shape give the best result per cost,
instead of guessing. Cost is a quota here (an org daily per-user limit shown in `/usage`), not a
personal bill, so the goal is "no waste", not "cheapest at any price".

## Where the numbers come from

`/usage` (in a Claude session) shows:

- **Per-model tokens and cost** for the session (input, output, cache read, cache write).
- **Prompt cache** line (requests, % served from cache, misses and their likely cause — e.g.
  "model changed, N tokens re-cached").
- **Spend limit**: org daily limit per user, amount spent today and when it resets.

Reference (pilot, 2026-12-15; trivial tasks, tiny project): a Haiku 4.5 turn ≈ $0.001, a Sonnet 5.5
turn ≈ $0.03, an Opus 5.5 skill turn ≈ $0.14 (mostly cache writes). List prices per million tokens
(input / output, first-party table, the org gateway may differ): Haiku 4.5 $1 / $5, Sonnet 5.5 $2 /
$10, Opus 5.5 $4 / $20. Allowed models: see `CLAUDE.md` §6.

## Quick way (2026-12-15)

`/usage-report [--days N]` (script `.agents/scripts/cost-report.py`) prints today's and the previous days' spend, per
session, with warnings for sessions whose context is huge. It is a LOCAL estimate at list price (de-duplicated: a
resumed session copies its history into a new file); `/usage` ("Spend limit") is the authority.

**What the first day taught** (measured on the real transcripts): $25 total, $24 of it in one 4.5-hour conversation
that reached 750k tokens (reads ≈ $9.5, cache re-writes ≈ $10.5 — 11 of them after pauses > 5 min ≈ $8 —, output ≈ $5);
the actual ticket work cost ~$1–2. What-if on that same conversation: 1-hour cache −27 %, auto-compact at 200k −43 %,
both −50 %. Applied: `autoCompactWindow: 200000`, `promptCacheTtl: "1h"` (verified: writes are recorded as 1h through
the corporate gateway), `aix` starts a fresh session when the previous one is > 150k tokens. Org meter at the time:
$300/day per user.

## Procedure (per ticket session)

1. Name the session after the ticket (`claude -n <CODE>`) so cost is attributable to a ticket.
2. When a task ends (a workflow, a plan, a review, a debugging session), run `/usage`.
3. Append ONE row to `.agents/usage/usage-log.md` (create the file on first use):

   | date | ticket | task type | models used | tokens in/out (cache r/w) | cost $ | cache misses | rework? | notes |
   |---|---|---|---|---|---|---|---|---|

   - **task type**: the workflow/skill name (e.g. `commit`, `analyze-plan`, `review`) or `adhoc`.
   - **rework?**: did the result need a second pass or a fix by the user (yes / no)? This matters
     as much as cost: a cheaper model that needs rework is not cheaper.
   - Do not log secrets; this file is local (it will be git-ignored with the other local data).
4. Because `/usage` is per session, run it before `/clear` or before closing the session.

## Weekly review (≈10 minutes)

Group the rows by task type and compare: total cost, number of turns, cache misses, rework rate,
and which model ran it. Decide per task type, with the table in front of you:

- Candidate for a **cheaper model** only if its rework rate is ~0 with the current model.
- Candidate for a **stronger model** (via skill `model:` or a fork) if rework or retries are high.
- Frequent **cache misses from model changes** → move that work to a `context: fork` skill or a
  dedicated short session instead of switching the model inside a long conversation.
- Check the **daily spend line** on the busiest days to see how close the limit gets.

Record any decision in `.agents/docs/design.md` and update `CLAUDE.md` §6 if the
default policy changes.

## Token-saving levers (check these before changing models)

- Keep sessions short and per ticket; `/clear` between unrelated stages (the ticket is re-injected
  from its files / hook).
- Do not switch models inside a long conversation; use `context: fork` for heavy skills.
- Delegate large reads/log analysis to sub-agents so they stay out of the main context.
- Keep `CLAUDE.md`, rules and skill descriptions short; load details on demand via skills.
- `rtk` compacts command output automatically through the project hook (do not run `rtk init -g`).
  Measure its effect with `rtk gain` (global: tokens saved, % saved, per-command history with
  `rtk gain --history`); it was at 43% saved over 160 commands before this hook.
- Delegate big reads to the `explorer` sub-agent (Haiku 4.5) and use the `codegraph` MCP for symbol /
  caller lookups instead of reading whole files.
- Prefer scoped tests/checks (already mandatory) and `safe-run.py` for heavy commands.

## Later (not built)

- Move the log to the local `usage.db` (SQLite) alongside the knowledge DB.
- Ask the org admins whether the OTEL telemetry already exposes Claude Code spend in a dashboard
  (Grafana); it would replace the manual log for totals, though not the per-task "rework" column.
