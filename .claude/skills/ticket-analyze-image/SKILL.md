---
name: ticket-analyze-image
description: Analyze a ticket's images and store a short context text for each (<file>.context.md in the ticket's DB record: description, areas of interest, image map, relevance). One image at a time, in the main chat. `new-only <names…>` analyzes just the images a sync brought (used by ticket-sync, no form); without arguments it analyzes every image that has no context yet and asks about re-analyzing the rest. `plan-only` lists what would be analyzed.
argument-hint: "[new-only <name>…] [plan-only]"
---

# ticket-analyze-image — short context text for ticket images

Ticket resolved at load: !`python3 .agents/scripts/ticket-session.py get 2>/dev/null`
Arguments: $ARGUMENTS

Given the ticket, inspect its images and store one SHORT context text per image as the document
`assets/<image file name>.context.md` of the ticket's DB record (for `assets/image_3.png` the document is
`assets/image_3.png.context.md`). Later skills read ONLY these texts, never the raw images.

> **COST DISCIPLINE — go straight to the deliverable.** Do not explore the codebase, do not read source files, no long
> reasoning. ONE image at a time: analyze → store its context → delete the temp copy → next. Keep every context SHORT:
> each section 1–4 short lines, ≤ ~120 words in total, no filler, no extra sections.

Rules that always apply:
- **Language**: the stored contexts are in ENGLISH; chat follows the user's language.
- **MAIN CHAT ONLY — NO SUB-AGENTS**: never delegate looking at an image to an `Agent`/sub-agent (they are not set up to
  analyze images). If this model cannot inspect images, STOP and tell the user to switch models.
- **PROHIBITED**: any git command. This skill only writes `assets/*.context.md` documents (and deletes its own temp copy).
  It never changes the ticket, the plan, comments, ClickUp or any repo.
- Ticket: use the one printed above; if empty, `Adopted ticket:` from the session context; if neither, ask with
  `AskUserQuestion` (list them with `python3 .agents/scripts/kdb.py list`), never guess, STOP if dismissed. Never call
  `ticket-session.py set`. Then `python3 .agents/scripts/kdb.py ensure <CODE>`.
- Never edit `.agents/tickets/**/*.md`; contexts are written ONLY with `kdb.py put`.

## 1. Which images

- Registered attachments: `python3 .agents/scripts/kdb.py browse attachments --files --list` (names such as
  `assets/image_3.png`, with `context text available` / `no context text`). Only image types count: png, jpg, jpeg,
  gif, webp, bmp, svg. The file lives at `.agents/tickets/<CODE>/<name>` (`.agents/tickets/closed/<CODE>/<name>` for a
  closed ticket).
- **`new-only <name>…` in the arguments** (non-interactive mode used by `ticket-sync`): analyze exactly those names and
  only if they have NO context yet; never overwrite an existing one; SKIP the re-analysis question; do not re-read the
  ticket (the caller has the context).
- **No names** (user ran it directly): analyze every image with `no context text`, plus any already-analyzed image the user
  selects in step 3.
- **`plan-only`**: print the list of images that would be analyzed (and the re-analysis question you would ask) and STOP;
  write nothing.

## 2. Ticket context (ONCE; skipped in `new-only`)

Read `ticket.md`, `plan.md` and the comments from the DB (`kdb.py get <CODE> ticket.md`, `plan.md`, `kdb.py browse comments
--all`), each ONCE, and keep only the essence: what the ticket is about, the reported error / expected behaviour and the
affected area. Do not re-read them and do not read source code.

## 3. Already-analyzed images (skipped in `new-only`)

If some images already have a context, ask with `AskUserQuestion` whether any of them changed and needs a NEW analysis
(overwrite): options **None (Recommended)** / **Yes, I will name them** (the user types the names in "Other"). Dismissed
or skipped = none. If there are none already analyzed, skip this step.

## 4. Analyze each image — ONE at a time

For each image, finish the whole cycle before the next:
1. **Resize first** to save tokens (fits within 1568×1568, never upscales):
   ```bash
   mkdir -p /tmp/aix-img && ffmpeg -y -loglevel error -i ".agents/tickets/<CODE>/<name>" -vf "scale='min(1568,iw)':'min(1568,ih)':force_original_aspect_ratio=decrease" "/tmp/aix-img/ctx-<basename>.png"
   ```
   If ffmpeg is unavailable or the image is already small, use the original.
2. **Look at it** with the `Read` tool on the resized copy, with one focused goal: describe it briefly and how it
   relates to the ticket goal — UI layout, key elements/regions, any error or message visible. Do not look at the
   original if the resized copy is enough.
3. **Write the context** to a temp file (Write tool, `/tmp/aix-img/<basename>.context.md`) with EXACTLY this structure:

   ```markdown
   # Image context: <file name>
   **Ticket:** <CODE>
   **Source:** <name as listed, e.g. assets/image_3.png>

   ## Description
   <1–3 short lines: what the image shows>

   ## Areas of interest
   <1–3 bullets: key regions/elements that matter>

   ## Image map
   <1–2 lines: layout/positioning, e.g. "top: header; center: table; bottom: error message">

   ## Relevance to ticket
   <1–2 lines connecting the image to the ticket's error/flow>
   ```
   It must be coherent with the ticket context. Then store it:
   `python3 .agents/scripts/kdb.py put <CODE> assets/<file name>.context.md --file /tmp/aix-img/<basename>.context.md --base-rev <N from `kdb.py rev <CODE> assets/<file name>.context.md`> --note "image context"`.
4. **Delete the temps**: `rm -f /tmp/aix-img/ctx-<basename>.png /tmp/aix-img/<basename>.context.md`.
5. Next image.

**Degrade, never fail**: if this model cannot inspect images or an image cannot be read, skip it, report it as pending,
and continue; this must NEVER fail the caller (`ticket-sync`) and must never be delegated to a sub-agent.

## 5. Report (in the user's language)

Images found / analyzed / skipped (already had a context, or not selected) / pending (could not inspect), and the
document name of each new or overwritten context. Remind that this skill writes only context documents.
