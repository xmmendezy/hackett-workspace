---
name: ticket-search
description: Search the history of ALL tickets (open and closed) — plans, decisions, comments, commit notes, PR descriptions, image context — with the local kdb index, then cross-check authorship in git. Use it when the user asks who changed something or why, whether a similar problem was solved before, or what another ticket decided, before rewriting code blindly.
argument-hint: "<what to look for>"
---

# ticket-search — what did we already decide / do? (Claude form, read-only)

Question: $ARGUMENTS
Current ticket (if any): !`python3 .agents/scripts/ticket-session.py get 2>/dev/null`

Read-only: never edit files, never write to ClickUp, never run heavy commands. Chat in the user's language.

## 1. Search the index

`kdb.py` searches the local SQLite/FTS5 knowledge DB, where every ticket document lives (tickets, plans, comments,
commit notes, PR descriptions, docs, reviews, image context, release notes). It masks secret-looking strings.

```bash
python3 .agents/scripts/kdb.py search "<words>" --not-ticket <CURRENT> --limit 10
```

- Default: all words must match (stemmed, ranked). If nothing: `--any` (OR). For identifiers, file
  paths, function names, SHAs, branch names use `--sub` (substring, ≥3 chars per term).
- Narrow with `--kind comment|plan|commit|commits|pr|review|docs|ticket|image-context|release`,
  `--ticket CODE`, `--location open|closed`. `--json` for structured output.
- Exclude the current ticket (`--not-ticket`) when looking for what OTHER tickets did.
- Try 2–3 phrasings (the feature name, the file/symbol, the error message) before concluding that
  nothing exists. Read the promising hits: `python3 .agents/scripts/kdb.py show <path-suffix>`.
- General knowledge (call transcripts, PDFs, notes added with `/knowledge-add`) is in the same index as `KN-…` records:
  they appear in normal hits; `--type knowledge` limits to them. to find what they say about a ticket use the `--ticket` procedure of `knowledge-view` (you judge by meaning).
- `kdb.py list [--location closed]` lists tickets with status / points / document counts;
  `kdb.py stats` shows what is indexed.

## 2. Who changed the code, and when (git is the authority for this)

The index holds the ticket records, not the code history. For "who changed this / when / in which
ticket", use git, then map the commit back to a ticket with the index:

```bash
git -C <repo> log --all --oneline -S'<symbol or string>' -- <path>     # when it appeared/disappeared
git -C <repo> log --all --oneline --follow -- <path>                    # history of one file
git -C <repo> blame -L <a>,<b> <path>                                   # who wrote those lines
python3 .agents/scripts/kdb.py search <sha-prefix> --sub                # which ticket recorded that commit
```

`<repo>` = `web-ui`, `app-api` or `aix-ai-api` (the main checkouts hold the full history; a ticket's
worktree is `.agents/tickets/<CODE>/code/<repo>/`). The commit subject normally carries the ticket
code (`fix(AIBL-123): …`); the branch is `<type>/<CODE>`.

## 3. Answer

In the user's language, with evidence: ticket code, document path (and date), commit SHA, and the decision or
reason as written there. Separate what the records SAY from what you INFER. Be explicit about limits:
the search only covers tickets that are in this workspace's DB, decisions that were never written
down are invisible, and a missing hit is not proof that nothing was done. If a prior decision
conflicts with what the user wants to do now, point it out before suggesting a rewrite.
