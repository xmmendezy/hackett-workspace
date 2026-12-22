---
name: db-import
description: Import a ticket ZIP made by /db-export — MERGES it into the local knowledge DB (never replaces it): new tickets and documents are added, newer revisions are appended, images are restored, and a diverging document keeps the local text while the imported one is stored next to it. Same behaviour for 1 or 100 tickets. `/db-import <file.zip>`.
argument-hint: "<file.zip> [plan-only]"
disable-model-invocation: true
---

# db-import — merge a ticket ZIP into the DB

Arguments: $ARGUMENTS

Merges a transfer ZIP (from `/db-export`) into the local DB. It only ADDS; nothing local is overwritten or deleted, and a
backup of the DB is taken first. Reply in the user's language.

1. **The file**: the path in `$ARGUMENTS`; if absent, list `ls -t .agents/transfer/*.zip` and ask which one with
   `AskUserQuestion` (free text via "Other" for a path elsewhere).
2. **Inventory (always, before anything is written)**:
   ```bash
   python3 .agents/scripts/kdb.py import-zip <file> --inventory
   ```
   It prints the ZIP summary and a markdown table (one row per ticket: kind real/fake, documents and revisions, attachments
   and size, whether the ticket is already here and open/closed, and what the import would do: new ticket / new or
   updated documents / CONFLICTS / already up to date) plus the totals. Show it to the user as it is, then add one plain
   sentence of what it means (e.g. "3 new tickets, 2 get new revisions, 1 conflict"). Nothing is written at this point.
   **`plan-only`** in `$ARGUMENTS` → stop here. (`--list` is only the bare list of the ZIP; `--dry-run` prints every line.)
3. **Run it** — the user typing `/db-import` authorizes the merge; ask only when the preview shows `CONFLICT` lines or the
   user did not name every ticket (then ask whether to import all of them or only some, `--ticket <CODE> …`):
   ```bash
   python3 .agents/scripts/kdb.py import-zip <file> [--ticket <CODE> …]
   ```
4. **Report** per ticket: new / updated / merged (`commits.md`: the commit lists of both sides are united, never a conflict) / up to date / FAILED (a failed ticket imported nothing, the others are fine).
   For each `CONFLICT <doc>`: the local text was kept and the imported version is the document `conflicts/<time>/<doc>`
   of that ticket — offer to read both side by side and merge them by hand, never choose silently.
   General-knowledge records (`KN-…`, kind "knowledge" in the table) merge the same way and are never created as tickets;
   after importing them, `kdb.py mentions <CODE>` shows what they say about a ticket.
5. Imported tickets arrive WITHOUT code worktrees. To work on one: `./aix <CODE>` (and `/ticket-add-project` to create
   the worktrees from its branch on `origin`; for a closed ticket, `/ticket-create` recovers it).
6. Run `python3 .agents/scripts/kdb.py doctor --quick` at the end and report the result.
