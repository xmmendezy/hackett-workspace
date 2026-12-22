---
name: ticket-scan
description: Scans ClickUp for what changed since the last baseline (new comments, status changes, new tickets, cancelled/closed tickets) on the tickets assigned to me, prints a report with a recommended action per ticket, and — after the user approves — runs the matching skills (ticket-sync pull / ticket-create / ticket-close) with the right ticket codes.
argument-hint: "[plan-only]"
disable-model-invocation: true
---

# ticket-scan — ClickUp "notifications + assignments" inbox

Arguments: $ARGUMENTS

Tells the user **what happened** in ClickUp since the last scan and **what to do about it**, then executes the approved
actions. It is the "notifications + assignments" inbox for the tickets assigned to me.

> **🌐 LANGUAGE: ALL generated content MUST be in ENGLISH** (the chat follows the user's language).

**🚩 PROHIBITED**: NEVER write to ClickUp. This skill only reads ClickUp and runs the local skills the user approves.
The scan itself is read-only (`CLICKUP_READ_ONLY=1`).

- **`plan-only`** in `$ARGUMENTS`: report in the user's language what the scan would do (baseline present or not) and stop — do NOT
  run `scan` (it updates the baseline), nothing else.

---

## 1. Determine the ticket — not needed here

This skill is **not tied to a single ticket** (it scans many). It does NOT need the session's ticket. Skip the ticket
lookup.

## 2. Auth gate

The scan script gates on `clickup-cli auth whoami`. If unauthenticated, it prints the `clickup-cli setup` instruction
and exits non-zero. Relay that and STOP.

## 3. First run — initialize the baseline (once)

If `.agents/sync-status.json` does NOT exist, this is the first run. Initialize the baseline from the current ClickUp
state so we do NOT report everything as new:

```bash
python3 .agents/scripts/ticket-sync.py scan --init
```

- It prints `BASELINE INITIALIZED: <N> tickets` and writes `.agents/sync-status.json` (gitignored).
- Then run the normal scan (§4) to show the current state once, so the user can validate the baseline. On subsequent
  runs, only real deltas appear.

## 4. Scan for changes

```bash
python3 .agents/scripts/ticket-sync.py scan
```

(`scan` is the one `ticket-sync.py` command that is not per-ticket: it only reads ClickUp and the ticket folder names,
so it runs directly; it writes no ticket.)

- Prints `NO CHANGES` when nothing changed since the baseline.
- Otherwise prints grouped sections, each line ending with the recommended action:
  - `### New tickets (not in local)` → `create-ticket <CODE>` = `/ticket-create`
  - `### Closed/cancelled (local still open)` → `close-ticket <CODE>` = `/ticket-close`
  - `### Status changes` → `sync-ticket <CODE>` = pull (`/ticket-sync`)
  - `### New comments / updates` → `sync-ticket <CODE>` = pull (`/ticket-sync`)
- The scan updates the baseline at the end (so the next run only shows new deltas).

## 5. Present the report and ask for approval

Show the scan output to the user, then ask (with `AskUserQuestion`, or plain chat if the form is unavailable) which
actions to run:

- **Run all recommended actions** (recommended) — execute every action in the report.
- **Select specific tickets** — the user picks which ones.
- **None** — do nothing (the baseline is already updated; the changes will not reappear).

**Wait for the user's explicit answer. Do NOT execute anything before approval.**

## 6. Execute the approved actions

For each approved ticket, run the matching skill with its code:

| Action | Skill | What it does |
|---|---|---|
| `create-ticket <CODE>` | `ticket-create` (`.claude/skills/ticket-create/SKILL.md`) | create the ticket (pulls from ClickUp) |
| `sync-ticket <CODE>` | the **pull** of `ticket-sync` (`.claude/skills/ticket-sync/SKILL.md` §4–§6) | (a code whose `kdb.py state` is `fake` is never synced) `python3 .agents/scripts/kdb.py ensure <CODE>` then `python3 .agents/scripts/kdb.py sync-run <CODE> pull`; new images → `ticket-analyze-image new-only …` |
| `close-ticket <CODE>` | `ticket-close` (`.claude/skills/ticket-close/SKILL.md`) | close/archive the ticket |

- Run them **one at a time** (they touch the same ticket folders; do not parallelize).
- `ticket-create` and `ticket-close` are full skills — follow their own steps (worktrees, etc.); the code comes from the
  report, so they do not ask for it. The ticket of THIS session is not required to match: each action works on the code
  given by the scan.
- The `sync-ticket` action is the read-only pull (no ClickUp writes).
- If an action fails, report the exact error and continue with the next approved action.

## 7. Report (in the user's language)

- What was detected (the grouped report).
- Which actions the user approved and their result (done / failed / skipped).
- The baseline was updated by the scan; the next run shows only new deltas.

# IMPORTANT
- Run inside the workspace root (`.agents/` lives there).
- **Read-only scan**: `ticket-sync.py scan` never writes to ClickUp.
- **Approval gate**: never execute `ticket-create`/pull/`ticket-close` without the user's explicit yes.
- **Baseline**: `.agents/sync-status.json` is gitignored (per-machine). The first run initializes it; later runs show
  deltas only.
- **Scope**: only the tickets assigned to me (`task search --assignee <own id>`).
- **Closed statuses**: `cancelled`, `completed`, `resolved` → recommend `/ticket-close` when the local ticket is still
  open.
- **Anti-Freeze**: run the commands synchronously. No background/polling with waits >10s.
