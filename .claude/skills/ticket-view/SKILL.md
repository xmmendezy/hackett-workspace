---
name: ticket-view
description: "Show the adopted ticket (ticket.md: fields + summary; stored in the DB). `/ticket-view` = current text, `/ticket-view --fields` = only the fields (status, points, estimate, related plan), `/ticket-view --list` = its revisions, `/ticket-view <#|rN>` = an older revision. Use when the user wants to read the ticket (ver el ticket)."
argument-hint: "[--fields | --list | <#|rN>] [--ticket CODE]"
---

!`python3 .agents/scripts/kdb.py browse ticket $ARGUMENTS 2>&1`

The block above is the result of the query. Your reply MUST contain it VERBATIM and COMPLETE: never summarize,
shorten, translate or reword it, and do not replace it with your own description (a list or table goes inside a
fenced code block; a document is reproduced exactly as it is). After it, add at most ONE short line in the user's language (for
example what the numbers mean or how to open one). If the block starts with `kdb:` it is an error: explain it
briefly in the user's language and what to do (for example open the ticket with `aix <CODE>`). When showing the whole ticket (no `--fields`/`--list`/revision argument), also
run `python3 .agents/scripts/kdb.py mentions <CODE>` (the viewed ticket) and show only its "linked" sections (links already
confirmed) under a "Linked general knowledge" line; say nothing when there are none. This view is quick and does not judge:
for the full search of related context offer `/knowledge-view --ticket <CODE>`.
Read-only: never edit anything.
