---
name: db-export
description: Export tickets to a ZIP (documents with their full revision history, sync state and the attachment/image files) to hand work to another developer or to move it to another machine. One ticket, several, or (no codes) all. FAKE tickets are left out unless `--include-fake`. The ZIP is saved in a git-ignored folder inside .agents/. `/db-export [CODE …]`.
argument-hint: "[CODE …] [--include-fake] [--include-knowledge | --knowledge-only] [--no-raw]"
disable-model-invocation: true
---

# db-export — pack tickets into a ZIP

Ticket resolved at load: !`python3 .agents/scripts/ticket-session.py get 2>/dev/null`
Arguments: $ARGUMENTS

Creates a transfer ZIP of tickets from the local knowledge DB. It is read-only toward the DB and ClickUp. Reply in the
user's language; everything generated stays English.

1. **Which tickets**: codes in `$ARGUMENTS` → exactly those; NO codes → ALL tickets (never ask which, never use an `all`
   argument). FAKE tickets (local-only, see `/ticket-create --fake`) do not travel unless `--include-fake` is given; an
   explicit fake code without the flag is refused by the script — relay it.
   **General knowledge** (`/knowledge-add` records): `--include-knowledge` adds all of it to the ZIP, `--knowledge-only`
   exports only it (no tickets, no codes), `--no-raw` leaves the raw sources out and ships only the digests (use it when
   the raw transcripts should stay on this machine). Without these flags knowledge is not exported.
2. **Export**:
   ```bash
   python3 .agents/scripts/kdb.py export-zip [<CODE> …] [--include-fake]     # no codes = every ticket
   ```
   (`--location open|closed` limits the no-codes form.) The ZIP goes to `.agents/transfer/` (git-ignored, mode 600) unless
   the user names another path (`--to <file>`).
3. **Report**: the path, the size, the tickets with their document/attachment counts, and any `WARNING` (attachment
   files missing on disk). Tell the user what to hand over: the ZIP **and** that the code lives in the work branches
   (`<type>/<CODE>`), which the receiving developer gets from `origin` — the ZIP carries no code. If the branch was
   never pushed, say so (`/deploy-iop` or `/deploy-dev` push it).
4. The ZIP holds ticket content (comments, images): remind the user to send it only through a channel they trust, and
   never to commit it. Never open or print the ZIP's content in the chat.
