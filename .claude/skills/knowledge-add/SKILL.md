---
name: knowledge-add
description: Add general knowledge to the DB — a Teams call transcript (.vtt, .docx or pasted text), a PDF, a document or a note. Stores the raw source and an English digest (decisions, action items, EVERY ticket mentioned — yours or not — people, open questions). `/knowledge-add <file path | pasted text>`.
argument-hint: "<file path> [call|pdf|document|note] [title]"
disable-model-invocation: true
---

# knowledge-add — feed the general knowledge

Arguments: $ARGUMENTS
Current ticket (if any): !`python3 .agents/scripts/ticket-session.py get 2>/dev/null`

Stores a source and its digest in the local knowledge DB (records `KN-<hash>`, type `knowledge`; they are never listed as
tickets). Reply in the user's language; everything stored is **English** (translate the digest; keep names and quotes as said).

1. **Source**: a file path in `$ARGUMENTS`, or the text pasted in the message (write it to `/tmp/aix-kn-src.txt`). A PDF
   without `pdftotext`: read its pages with the Read tool and save the text to a temp file. Never inspect raw images.
2. **Kind and metadata**: `call` (transcript), `pdf`, `document` or `note`; infer it from the extension/content. Title and
   date from the arguments or the content (a call: its meeting name and date; otherwise today). Ask the user only when
   the title or kind cannot be inferred.
3. **Store the raw source**:
   ```bash
   python3 .agents/scripts/kdb.py knowledge-add --title "<title>" --kind <kind> --date <YYYY-MM-DD> --origin "<file name or channel>" --file <path>   # or --stdin
   ```
   `ADDED KN-xxxxxxxx` → continue. `EXISTS KN-…` (exit 3) → the same text was stored before: tell the user and stop, unless
   its `digest.md` is missing (then write it).
4. **Digest — link topics to tickets by what they DO, not by code** (people almost never say the code):
   1. Load the catalog: `python3 .agents/scripts/kdb.py catalog` (the user's own tickets: code, open/closed, status,
      title and what each does). Tickets in this DB are the user's; a topic about a ticket that is not in it belongs to
      someone else (or has no ticket yet).
   2. Read the source in parts when it is long (> ~40k characters: save `kdb.py get KN-… source.md` to `/tmp` and read it
      with the Read tool by line ranges), listing the topics of each part, then merge.
   3. Write `/tmp/aix-kn-digest.md` with exactly this structure (omit a section only when empty):
      - `# <title> — <date>` and a 2–4 line `## Summary`.
      - `## Topics` — one `### <short topic name> [HH:MM if known]` block per subject discussed (a feature, bug, request,
        blocker, decision), 2–6 lines: what is being done or expected, who said it, outcome. Then ONE line
        `Ticket: <CODE> (high|medium|low — <why: the words or behaviour that match>) — mine` for each matching ticket of the
        catalog, or `Ticket: none in my DB — <owner if said>` when it is someone else's work or unclear. A code spoken or
        written in the source is `high`. Match on meaning (what it changes, who asked, what is expected); two plausible
        tickets → list both with their confidence; never force a match. Every real topic gets a block, even with no ticket:
        it must survive a future handover. Small talk is skipped.
      - `## Decisions`, `## Action items` (`owner — task — due`), `## People and roles`, `## Open questions`.
      - **Mine**: a catalog ticket is the user's; an action item is the user's when the transcript alias
        (`python3 .agents/scripts/workspace.py notes`, key `transcript_alias`; if missing, match the speaker names with
        the IOP identity from `workspace.local.json` and, when one candidate fits, save it with
        `workspace.py note transcript_alias "<name>"`) owns it. Do not guess: write `owner unknown`.
      - Facts only; quote short phrases for anything ambiguous; mask secrets.
   ```bash
   python3 .agents/scripts/kdb.py put KN-… digest.md --file /tmp/aix-kn-digest.md --base-rev 0 --note "knowledge-add"
   ```
5. **Report**: the code, the kind/date, then per topic the linked ticket(s) with their confidence — mine first, `medium`
   and `low` links called out so the user can correct them (a correction = rewrite that line with `put … --base-rev N`)
   — the topics with no ticket of the user's, and the actions that touch the user. Offer, never do on your own: copying a relevant line into a ticket's comment.

Never write the source or digest into a ticket's documents, ClickUp, or any file under `.agents/`. Never paste secrets
found in a source into the digest (mask them).
