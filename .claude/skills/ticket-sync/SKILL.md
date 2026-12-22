---
name: ticket-sync
description: Sync the adopted ticket with ClickUp — pull (read-only, the default) brings the summary, fields, comments and attachments into the ticket's record in the DB; push (status, points, estimate) and comment (post to ClickUp) are confirm-gated. Use it to see what changed in ClickUp before continuing a ticket.
argument-hint: "[pull|push|comment|all] [CODE] [dry-run]"
disable-model-invocation: true
---

# ticket-sync — ClickUp ⇄ the ticket's record in the DB

Ticket resolved at load: !`python3 .agents/scripts/ticket-session.py get 2>/dev/null`
Arguments: $ARGUMENTS

ClickUp is the source of truth for the ticket's summary and fields. The ticket's content lives in the
knowledge DB (there are no ticket markdown files). Every ClickUp operation goes through
`python3 .agents/scripts/kdb.py sync-run <CODE> <subcommand> [flags]`: it runs `ticket-sync.py` on a temporary
copy of the ticket, stores what changed in the DB (new revisions, new comments, sync state) and deletes the
copy. Never run `ticket-sync.py` directly for pull/push/comment/all, and never read or edit `.agents/tickets/`
markdown files.

Rules that always apply:
- **Language**: chat in the user's language; everything written to the DB in English.
- **ClickUp writes** (`push`, `comment`, `all --yes`) happen ONLY after a `--dry-run` preview, the user's
  explicit "yes" in an `AskUserQuestion` form, and the script's `--yes` flag. Dismissed or skipped form = NO.
  Never write on your own initiative. `pull` is read-only toward ClickUp.
- Relay any non-zero exit verbatim and never retry blindly. Never open a browser. Never log in for the user.
  Run commands synchronously (no background/polling).
- NEVER run heavy commands here (this skill needs none). Treat any exit 3 at any point as the auth gate: relay the
  `clickup-cli setup` instruction and STOP.
- **PROTECTED, never deleted or overwritten by a pull**: the work log, the commit notes (`commits.md`, `commits/`), the
  plans (`plan.md`, `plans/`), `docs.md` and `summary.local.md`.
- Images: only the NEW images that a pull brings are analysed (§6, automatically); old images without a context are
  not needed any more and no context is ever created for them.

> **FAKE ticket guard.** If `python3 .agents/scripts/kdb.py state <CODE>` prints `fake`, STOP: a fake ticket is local-only and
> ClickUp is never read or written for it (`sync-run` refuses it with exit 5). Tell the user, in their language; do nothing else.

## 1. Ticket

- Use the ticket printed above; if empty, use `Adopted ticket:` from the session context; if neither, ask which
  ticket with `AskUserQuestion` (list them with `python3 .agents/scripts/kdb.py list`; never guess). Do NOT call
  `ticket-session.py set`.
- If `$ARGUMENTS` contains a ticket code that differs from the bound ticket, STOP: this session belongs to the
  bound ticket; tell the user to open the other one with `aix <CODE>`. If no ticket is bound, the code in
  `$ARGUMENTS` is used.
- `python3 .agents/scripts/kdb.py ensure <CODE>` must succeed (it moves the ticket into the DB the first time;
  the session hook normally did it already). If it fails, relay the error and STOP; for an unknown ticket tell the
  user to run `/ticket-create` first.

## 2. Auth gate (before anything else)

```bash
python3 .agents/scripts/ticket-sync.py status <CODE>
```

Exit `0` prints `AUTH: <user>`, `WORKSPACE: <id>`, `SYNCED: yes|no` → continue. Exit `3` prints
`ERROR: clickup-cli not authenticated. Run: clickup-cli setup` → relay that exact instruction and STOP (the user
must authenticate; do not try it yourself).

## 3. Operation

The first word of `$ARGUMENTS` (`pull`, `push`, `comment`, `all`) is the operation; when the user already stated it
(for example `/ticket-sync pull`), do NOT ask. With **no operation**, ask which direction to run with `AskUserQuestion`
(like the original): **Pull — read-only, recommended** (bring ClickUp changes into the ticket; sends nothing) / **Push**
(send the stored status, points and estimate; confirm-gated) / **Comment** (post a comment document; confirm-gated) /
**All** (pull, then push; push still needs `--yes`). Wait for the answer; never assume a write operation. A dismissed or
skipped form means Pull at most, never a write.

Script reference: `pull` (read-only: summary, fields, new comments, new attachments, sync state; prints a `PLAN`
first, `NO CHANGES` when nothing differs) · `push` (local Status / Sprint points / Estimated time → ClickUp;
refuses without `--yes`, exit 5) · `comment --text @<file>` (posts a comment document; refuses without `--yes`) ·
`all` (pull, then push only with `--yes`). Flags: `--yes`, `--dry-run`, `--output json`. Exit codes: 0 ok · 2
usage · 3 auth · 4 no ticket · 5 write refused · 6 ClickUp error. The ticket code is added automatically by
`sync-run` (write `sync-run <CODE> pull`, not `pull <CODE>`).

## 4. Pull (read-only)

```bash
python3 .agents/scripts/kdb.py sync-run <CODE> pull --dry-run
```
Show the `PLAN` to the user. If it says `NO CHANGES`, report that and stop. If `$ARGUMENTS` contains `dry-run`,
stop here too (nothing was written anywhere). Otherwise apply:
```bash
python3 .agents/scripts/kdb.py sync-run <CODE> pull
```
The last line `-- stored in the DB: …` lists exactly what changed (`new comments/<date>.md`, `updated ticket.md (rev N)`,
`new attachment assets/<file>`, `updated sync state`). The previous summary is kept as the document
`summary.local.md`; every replaced document keeps its earlier text as an older revision (`/ticket-view --list`).

## 5. Pull result

The last line `-- stored in the DB: …` lists exactly what changed (summary/fields, new comments, new attachments, sync state). It goes into the report (§9).

## 6. New images (automatic, like the original)

Only the attachments reported as `new attachment …` by THIS pull and that are images (png, jpg, jpeg, gif, webp, bmp,
svg) count. (`sync-run` runs the script with `--no-analyze`: old images without a context are never "pending", they
are not needed any more.) For those new images, ALWAYS and without asking, run the `ticket-analyze-image` skill in
new-only mode by following `.claude/skills/ticket-analyze-image/SKILL.md` (chained: `Read` that SKILL.md and execute its steps inline in THIS turn — never via the `Skill` tool, never ask the user to type it) with `new-only <name> [<name> …]` (names as printed, e.g.
`assets/image_3.png`). It works in the MAIN chat, one image at a time, never with sub-agents, and stores each context
text in the DB. Skip it only if the user said so; if the images cannot be inspected, report them as pending and
continue. Never fail the sync because of images.

## 7. Push (confirm-gated)

Only for `push` (or `all`):
1. Preview: `python3 .agents/scripts/kdb.py sync-run <CODE> push --dry-run`.
2. Show what would be written: `Status` → ClickUp status, `Sprint points` → points, `Estimated time` → estimate. If
   the stored values are placeholders or empty, say so and recommend running `ticket-prepare` first.
3. Ask with `AskUserQuestion`: "Apply these values to ClickUp now?" → options **Yes, apply** / **No, keep local**.
   Only "Yes, apply" runs `python3 .agents/scripts/kdb.py sync-run <CODE> push --yes`.
4. For `all`: `sync-run <CODE> all --yes` only after the same "Yes".

## 8. Comment (confirm-gated)

Only for `comment`:
1. The comment must exist as a document (normally written by `ticket-write-comment`, e.g. `comments/<date>[-n].md`; check
   with `kdb.py ls <CODE> --kind comment`); if not, run `ticket-write-comment` first by following `.claude/skills/ticket-write-comment/SKILL.md` (chained: `Read` that SKILL.md and execute its steps inline in THIS turn — never via the `Skill` tool, never ask the user to type it), then continue.
2. Preview: `python3 .agents/scripts/kdb.py sync-run <CODE> comment --text @.agents/tickets/<CODE>/comments/<file> --dry-run`
   (the `@` path is resolved inside the temporary copy that `sync-run` builds from the DB).
3. Ask with `AskUserQuestion`: "Post this comment to ClickUp now?" → **Yes, post** / **No, keep local**. Only "Yes,
   post" re-runs the command with `--yes` instead of `--dry-run`.
4. Report `COMMENTED <CODE>` or the exact error. The stored document stays the source of truth.

## 9. Report

The operation run and its exit code · the `PLAN` (or `NO CHANGES`) printed by the pull · what changed in the DB: summary replaced?,
fields updated (which), N new comments, N new attachments, documents created · image analysis: how many new images, analyzed,
skipped (and why) · writes: what was sent to ClickUp (`PUSHED` / `COMMENTED`) or that nothing was written because the user declined
or `--dry-run` was used.
