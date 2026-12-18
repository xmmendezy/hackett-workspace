---
name: ticket-attachments
description: "Browse the attachments of the adopted ticket (adjuntos / im\u00e1genes; files kept in the DB store). `/ticket-attachments --list` = every file with whether it has context text, `/ticket-attachments <#|name>` = the context text of an image (raw images are never inspected), `/ticket-attachments --count`."
argument-hint: "[--list | --count | <#|name>] [--ticket CODE]"
---

!`python3 .agents/scripts/kdb.py browse attachments $ARGUMENTS 2>&1`

The block above is the result of the query. Your reply MUST contain it VERBATIM and COMPLETE: never summarize,
shorten, translate or reword it, and do not replace it with your own description (a list or table goes inside a
fenced code block; a document is reproduced exactly as it is). After it, add at most ONE short line in the user's language (for
example what the numbers mean or how to open one). If the block starts with `kdb:` it is an error: explain it
briefly in the user's language and what to do (for example open the ticket with `aix <CODE>`). Read-only: never edit anything.
