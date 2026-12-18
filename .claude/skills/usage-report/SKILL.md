---
name: usage-report
description: Show how much Claude Code has spent today and in the previous days (gasto / consumo), per session, with warnings when a session's context is so big that every message is expensive. Estimated from local usage records at list price. `/usage-report --days 7` for a longer look.
argument-hint: "[--days N] [--all-projects]"
---

# usage-report — what did Claude cost today? (Claude form, read-only)

Arguments: $ARGUMENTS

1. Run `python3 .agents/scripts/cost-report.py $ARGUMENTS` with the Bash tool and show its output to the user
   VERBATIM (inside a fenced code block). It reads only token counts from local records, never conversation text.
2. Then add at most three short lines in the user's language: what dominates the spend, and the concrete next step if the report
   shows a WARNING (a session with a huge context → finish it and reopen the ticket with `aix`, or compact it;
   "cold rewrites" → keep the 1-hour cache and avoid long idle gaps inside a very large conversation). If nothing is
   wrong, say so in one line.
3. Remind them that the authority is the organization's meter (`/usage`, "Spend limit" line) and that the figure here
   is an estimate at list price which excludes one-off `claude -p` runs.
Read-only: change nothing.
