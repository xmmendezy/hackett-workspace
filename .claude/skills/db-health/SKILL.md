---
name: db-health
description: Check the health of the ticket database and its backups (salud de la base de datos); if it is damaged, restore the latest healthy backup after asking (the damaged file is kept). Use it after a health warning at session start, or whenever the user doubts the stored data. `/db-health backup` forces a backup now.
argument-hint: "[backup]"
disable-model-invocation: true
---

# db-health — is the ticket database healthy?

Arguments: $ARGUMENTS

The ticket content of every adopted ticket lives in ONE local SQLite database (`.agents/db/knowledge.db`) with
a full revision history, a daily backup (kept in `~/.local/share/aix-kdb-backups/`, the 14 latest) and a
backup before each ticket adoption. Reply in the user's language; never ask the user to type commands.

1. Run `python3 .agents/scripts/kdb.py doctor` (full integrity check, search-index check, revision consistency) and
   `ls -lt ~/.local/share/aix-kdb-backups | head -6` (the backups).
   If `$ARGUMENTS` contains `backup`: run `python3 .agents/scripts/kdb.py backup` first and report its result.
2. **`DOCTOR: ok`** → tell the user it is healthy: number of stored documents, date and size of the latest backup, and
   any WARNING (for example attachment files missing on disk; their text is still in the DB). Stop.
3. **Only the search index is inconsistent** → it is derived data and can be rebuilt without risk:
   run `python3 .agents/scripts/kdb.py doctor --rebuild-index`, then report.
4. **Any other PROBLEM** (damaged file, broken revisions): do NOT write anything to the DB. Explain in plain the user's language
   what was detected. Then ask with `AskUserQuestion`: "Restore the latest healthy backup?" with the options
   **Yes, restore the latest backup (dated …)** / **Choose an older backup** / **Do nothing for now**. Say clearly
   that everything written after that backup will not be in the restored DB (the damaged file is kept next to it as
   `knowledge.db.damaged-<time>`, never deleted).
   - Only on "Yes": `python3 .agents/scripts/kdb.py restore` (or `restore --from <file>` for an older one). Then run
     `doctor` again and report the result. A restore is refused if the backup itself is damaged: try the next older one.
   - After a restore, tickets worked on since that backup may have lost their latest edits: say so, and suggest
     `/ticket-sync` (ClickUp content comes back by itself) and checking `/ticket-comments --last` and `/ticket-plans`.
5. Never delete or move any file other than through these commands.
