---
name: knowledge-view
description: Browse the general knowledge (call transcripts, PDFs, documents, notes) stored in the DB. `/knowledge-view` lists it, `/knowledge-view <KN-code|#>` shows a digest, `--source` shows the raw text, `<words>` searches it, `--ticket <CODE>` shows what it says about a ticket.
argument-hint: "[KN-code | # | words | --ticket CODE | --source]"
---

# knowledge-view — read the general knowledge (read-only)

Arguments: $ARGUMENTS
Current ticket (if any): !`python3 .agents/scripts/ticket-session.py get 2>/dev/null`

Read-only. Reply in the user's language.

- No arguments: `python3 .agents/scripts/kdb.py list --type knowledge` — numbered list (code, kind, date · title).
- `KN-xxxxxxxx` or a list number: `python3 .agents/scripts/kdb.py get KN-… digest.md`; with `--source` the raw
  `source.md`; a missing digest → say so and offer `/knowledge-add` to write it.
- `--ticket <CODE>` (default: the current ticket): **find the context that bears on that ticket — you judge it, no script
  decides.** Calls rarely name tickets: people describe what the work does and expects, so relevance is by meaning.
  1. Read the ticket: `kdb.py get <CODE> ticket.md` (and `plan.md` / the latest comment when they exist) until you know
     what it changes, for whom, who asked for it and what symptoms or expectations it names.
  2. Scan the sources: `kdb.py knowledge-index [--since 120]` (summary, topics and tickets named per source).
  3. Pick every source that could bear on the ticket — same feature or area, same symptom, the same people asking,
     decisions or constraints that would affect how it is built — **even if no word of the ticket appears in it**.
     Read those digests (`kdb.py get KN-… digest.md`) and, when a topic is ambiguous, the raw `source.md` around it.
     Extra `kdb.py search "<synonyms>" --type knowledge` queries are fine; `kdb.py mentions <CODE>` is only a hint
     (it matches the code and shared words), never the criterion.
  4. Answer: per source its date and the relevant facts (who said what, decision, expectation, blocker), how confident you
     are the topic is this ticket, and what it changes for the work. "Nothing relevant" is a valid answer; never invent
     links. Store a link you are confident about: `kdb.py knowledge-link <KN-code> <CODE> --evidence "<why>"` (appends one
     line to that digest).
- Any other words: `python3 .agents/scripts/kdb.py search "<words>" --type knowledge` (add `--sub` for codes and names),
  then show the best hits.

A missing hit is not proof nobody discussed it: only sources added with `/knowledge-add` are here.
