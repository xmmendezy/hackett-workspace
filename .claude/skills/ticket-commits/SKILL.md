---
name: ticket-commits
description: "Browse the commits recorded for the adopted ticket (commits; stored in the DB). `/ticket-commits` = the commit index (SHAs per repo), `/ticket-commits --list` = numbered list of the commit notes, `/ticket-commits <#|date|name>` = one note, `/ticket-commits --last`, `/ticket-commits --all`."
argument-hint: "[--list | --last | --all | --count | <#|date|name>] [--ticket CODE]"
---

!`python3 .agents/scripts/kdb.py browse commits $ARGUMENTS 2>&1`

The block above is the result of the query. Your reply MUST contain it VERBATIM and COMPLETE: never summarize,
shorten, translate or reword it, and do not replace it with your own description (a list or table goes inside a
fenced code block; a document is reproduced exactly as it is). After it, add at most ONE short line in the user's language (for
example what the numbers mean or how to open one). If the block starts with `kdb:` it is an error: explain it
briefly in the user's language and what to do (for example open the ticket with `aix <CODE>`). Read-only: never edit anything.
