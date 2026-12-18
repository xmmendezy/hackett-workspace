---
name: ticket-write-docs
description: Generates the complete task documentation for a ticket (docs.md in the ticket's DB record) from its ticket, plans (current + history) and comments, with manual actions, technical behavior/rationale, dependencies and a test guide.
argument-hint: "[CODE] [plan-only]"
---

# ticket-write-docs — ticket task documentation

Ticket resolved at load: !`python3 .agents/scripts/ticket-session.py get 2>/dev/null`
Now: !`date '+%Y-%m-%d %H:%M'`
Arguments: $ARGUMENTS

Generates the complete documentation of a ticket's task as the document `docs.md` of the ticket's record in the
knowledge DB, based on the ticket instance, its plans (`plan.md` + history) and its comments. Fixed sections, omitting
any that do not apply to the ticket. Called on its own or automatically by `/deploy-dev` when `docs.md` is missing.

Rules that always apply:
- **Language**: chat in the user's language; the generated document in ENGLISH. Never Spanish in outputs.
- **PROHIBITED**: NEVER `git add`, `git commit`, `git push` or `git reset`. This skill ONLY writes the document
  `docs.md` (a new revision) — it touches no other document, no ClickUp, no repo.
- **Ticket documents live in the knowledge DB**: read/write them ONLY with
  `python3 .agents/scripts/kdb.py get|put|rev|ls|history|show <CODE> …` through temp files in `/tmp`; never Read/Edit
  `.agents/tickets/**/*.md`.
- **Questions** go through `AskUserQuestion`. If it cannot render, ask in plain chat text and wait for a typed answer —
  NEVER answer yourself. A dismissed/skipped form = STOP and re-ask.
- **Anti-Freeze**: run the commands synchronously. No background/polling with waits >10s.
- **`plan-only`** in `$ARGUMENTS`: do §1–§4 reading only and report in the user's language which sections the document would have
  and which cross-ticket dependencies were found; no question, nothing written. Stop there.

## 1. Determine the ticket (session memory first)

- Use the ticket printed above and state `Adopted ticket: <CODE>` — do NOT ask. If empty, use `Adopted ticket:` from
  the session context.
- If neither is available, ask with `AskUserQuestion` (suggest the existing tickets from
  `python3 .agents/scripts/kdb.py list --location open`; free text via "Other"); require confirmation.
  **There is NO default ticket**: if the user dismisses or skips the question, STOP and re-ask. Never generate with
  guesses. Never call `ticket-session.py set`.
- A `<CODE>` in `$ARGUMENTS` that differs from the bound ticket → STOP: tell the user to open it with `aix <CODE>`.
- `python3 .agents/scripts/kdb.py ensure <CODE>` must succeed (it moves the ticket into the DB the first time it is
  used); otherwise ABORT and tell the user to run `/ticket-create` first.

## 2. Check for an existing docs.md

`python3 .agents/scripts/kdb.py rev <CODE> docs.md` → N (`0` = it does not exist).
- If it already exists (N ≥ 1): ask with `AskUserQuestion` whether to **regenerate** (a new revision replaces the
  current text; the old one stays in the revision history) or **keep** the existing one. "Keep" → ABORT.
  "Regenerate" → proceed.

## 3. Read the sources

Read ALL of these (they are the ONLY sources — do NOT read data-prerequisite, validation, or any other existing docs):

1. `kdb.py get <CODE> ticket.md` (summary, status, affected URL, work log).
2. `kdb.py get <CODE> plan.md` (current plan — all sections).
3. The plan history, all versions, sorted by name: every `plans/*.md` listed by `kdb.py ls <CODE> --kind plan`
   (`kdb.py get <CODE> plans/<name>`) plus, when `kdb.py history <CODE> plan.md` shows earlier revisions of `plan.md`
   (a regenerated plan is a new revision), those revisions (`kdb.py get <CODE> plan.md --rev <n>`).
4. All comments, sorted by name: `kdb.py ls <CODE> --kind comment` → `kdb.py get <CODE> comments/<name>`.
5. **IMAGES — use `.context.md` only**: if the ticket references images, use only the `<file>.context.md` texts
   (`kdb.py get <CODE> assets/<file>.context.md`; `kdb.py browse attachments --list` shows which have one); never
   inspect raw images (sub-agent models cannot analyze images).

## 4. Scan for cross-ticket dependencies

- List the other ACTIVE tickets: `python3 .agents/scripts/kdb.py list --location open`, EXCLUDING `<CODE>` (closed
  tickets are not active).
- Read each other ticket's `ticket.md` and `plan.md` (if present) READ-ONLY with
  `python3 .agents/scripts/kdb.py show <OTHER>/ticket.md --max-chars 200000` (and `<OTHER>/plan.md`; this works without
  adopting the ticket) and look for overlaps with the current ticket: same modules/files/pages/endpoints (e.g. both
  touch `opportunities/`, `sales-intelligence`, the same component or API).
- Record any overlapping ticket(s) as cross-ticket dependencies.

## 5. Generate docs.md

Generate the document with EXACTLY this structure (omit sections that do not apply to the ticket; always keep the
header):

```markdown
# Docs: <ticket title>
**Ticket:** <CODE>
**Created:** <YYYY-MM-DD HH:MM>

## Manual actions
<what a human must do that is not code: deployments, config changes, environment setup, data
seeding, DB access, migrations, manual backoffice steps. From the plan's out-of-scope /
verification notes and comments. If none: "None.">

## Technical behavior
<how the change works internally: modules, flows, endpoints, data flow, key components. From
the plan's implementation details.>

## Technical rationale
<WHY: design decisions, trade-offs, patterns chosen, alternatives rejected. From the plan's
design decisions section.>

## Dependencies
- **Technical:** <libraries, services, schemas, env vars, external systems the change depends
  on> (or "None.")
- **Other tickets:** <any overlapping active tickets found in step 4, with their codes and a
  one-line reason> (or "None.")

## Test guide
<how to test: environments, QA steps per entry point, data prerequisites, expected results,
regression checks. From the plan's verification section and the comments' testing notes.>
```

`<YYYY-MM-DD HH:MM>` = the `Now:` value printed above (re-check with `date '+%Y-%m-%d %H:%M'` if in doubt).

Rules:
- English only; content grounded in the sources (never invent).
- Omit a section entirely if it does not apply (e.g. no manual actions → omit the section, do not write "None." for a
  whole section — except Dependencies, which always lists at least "None." for each sub-item when empty).
- Preserve technical detail that is useful to a developer who must operate, test, or justify the change.

## 6. Save

1. Write the generated text to `/tmp/aix-docs-<CODE>.md`, then store it as a new revision (`N` from §2; `0` when new):
   ```bash
   python3 .agents/scripts/kdb.py put <CODE> docs.md --file /tmp/aix-docs-<CODE>.md --base-rev <N> --note "ticket-write-docs"
   ```
   Exit 6 = CONFLICT (someone wrote meanwhile): re-read, merge, retry — nothing is lost.
2. Do NOT touch any other document.

## 7. Report (in the user's language)

Notify the user:
- The document written: `docs.md` of `<CODE>` (revision number), viewable with `/ticket-docs`.
- Sections included (and which were omitted as non-applicable).
- Cross-ticket dependencies found (if any).
- Reminder: this skill writes ONLY `docs.md`; it does NOT touch the ticket, plans, comments, ClickUp, or any repo.

# IMPORTANT
- Run inside the workspace root (`.agents/` lives there).
- Sources are ONLY ticket + plan + plan history + comments (+ other active tickets' ticket/plan for §4) — do NOT read
  other docs.
- **IMAGES**: use only `.context.md` texts; never inspect raw images.
- This skill ONLY creates/overwrites (as a new revision) the document `docs.md`.
