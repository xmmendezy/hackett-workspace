---
name: ticket-write-comment
description: Generate a ClickUp comment for the adopted ticket (reading the previous comments for continuity), store it in the ticket's DB record (comments/<date>[-n].md) with its Work-log reference, then loop "Publish comment" / "Modify" until the user approves — Publish posts it to ClickUp (confirm-gated, --yes). Followed (chained) by ticket-prepare, deploy-iop and deploy-dev; in RELEASE MODE (from deploy-prod) there is no ticket and it saves the DB document comment.md of the release record REL-<YYYYMMDD>.
argument-hint: "[plan-only]"
disable-model-invocation: true
---

# ticket-write-comment — ticket comment + publish loop

Ticket resolved at load: !`python3 .agents/scripts/ticket-session.py get 2>/dev/null`
Today: !`date +%Y-%m-%d`
Arguments: $ARGUMENTS

Generates a comment for a ClickUp ticket based on the ticket record and the history of previously generated comments.
The comment is stored in the knowledge DB (`comments/<date>[-n].md`, the source of truth) and, optionally, **posted to
ClickUp** behind an explicit choice (§8, `kdb.py sync-run <CODE> comment`).

Storage: ticket documents live in the knowledge DB — read/write them ONLY with
`python3 .agents/scripts/kdb.py get|put|rev|ls|sync-run <CODE> …` through temp files in `/tmp`; never Read/Edit
`.agents/tickets/**/*.md`. `python3 .agents/scripts/kdb.py ensure <CODE>` must succeed first (else ABORT: the ticket
does not exist — `/ticket-create`).

> **CHAINED USE:** this skill may be followed as a LAST step of another skill. The user's typing of the parent skill
> already authorizes the chain: you are reading this file BECAUSE the parent told you to, so run every step inline in the
> same turn (the `disable-model-invocation` flag only stops the model from starting this skill on its own; it does NOT
> block a chain). Never answer "only you can launch it" and never end the parent skill without the comment. When so, the **stage** is pre-answered
> (skip it) and the ticket is already known (skip the ticket lookup):
> - `ticket-prepare` → stage **`kickoff`** (work is starting).
> - `deploy-iop` → stage **`verification`** + environment **`iop`** when its validatability gate passed (this skill asks
>   **which URL**), or stage **`progress`** with NO testing environment when it found a blocker (see `deploy-iop` §6.5/§7).
> - `deploy-dev` → stage **`verification`**, environment **`dev`** (pre-answered). For this chain: **do NOT ask the URL
>   question** (dev has no per-user URL) and **NEVER mention IOP** — the sandbox is out of place here. The work is **in
>   `dev`**; do NOT say it "will be available after the merge/pipeline" and do NOT list the merge or the pipeline as
>   pending (those are the user's steps, and the user posts the comment only once it is done). **Do NOT request QA**:
>   QA happens in IOP, before `dev` — by the time the work is in `dev` it has already passed QA. Just inform that the
>   work is in `dev`.
> - `deploy-prod` → **RELEASE MODE (NO TICKET)**. A release is product-wide and has no ticket record, so in this chain:
>   - **Skip §1** (ticket lookup) and **§2** (ticket history) — there is no ticket and no comment history.
>   - **Skip the `## Work log` append** (§6, item 5) — there is no `ticket.md`.
>   - **Save as the DB document `comment.md` of the release record `REL-<YYYYMMDD>`** (given by `deploy-prod`; `kdb.py
>     put`, a re-run is a new revision) instead of the ticket's `comments/`.
>   - The "do NOT include the ticket title/code/summary" rule does not apply (there is no ticket).
>   - **Do NOT ask the URL question** — the release URLs are the PR URLs the release skill generated; use the slots
>     the release skill provides.
> In the ticket chained cases (`ticket-prepare`, `deploy-iop`, `deploy-dev`) still perform the **FULL save**: the
> comment document **AND** the `ticket.md` → `## Work log` reference (with the VERIFY step). In **RELEASE MODE** only
> the comment file is saved (there is no work log to update). The ClickUp **post** (§8) is still offered as a
> confirm-gated question in every mode, including when chained — except RELEASE MODE, where the post targets the
> release comment file.

> **LANGUAGE: ALL generated comments MUST be in ENGLISH.** NEVER Spanish in outputs (the chat follows the user's language).
> **SIZE: each comment should be 1,500-2,500 characters (soft limit).** Concise, no filler.
> **CONTENT: the comment lives INSIDE the ticket — do NOT repeat the ticket title, code, summary, or description.**
> Start directly with the stage label and the delta (what changed since the last comment).
> **QA is IOP-only**: QA happens in the IOP sandbox, **before** `dev`. A comment for `dev` never requests QA — the work
> already passed it. Only an IOP-stage comment can ask for QA.
> **VALIDATABILITY GUARD — no "available" if it cannot be tested.** `verification` and the `**Available for testing:**`
> line mean the ticket can be exercised **end to end today**. Before suggesting `verification` (or any
> "available/testable" wording), check for blockers: **data** not seeded/present, **config** not set (env var, flag,
> secret, webhook), **another ticket/feature** not deployed, or an **external party/decision** pending. If ANY blocker
> exists, use `progress` with a "code done, waiting on <dependency>" framing and do NOT add
> `**Available for testing:**`. Never claim more than is true; a "waiting on X" note is always acceptable.

**PROHIBITED**: NEVER post to ClickUp on your own initiative or call any ClickUp API directly. The ONLY permitted
ClickUp write is the confirm-gated `kdb.py sync-run <CODE> comment … --yes` in §8 — it requires the user's explicit
choice and the script refuses without `--yes` (`exit 5`). Use `--dry-run` to preview. The stored comment document is
always the source of truth.

**`plan-only`** in `$ARGUMENTS`: do §1–§2 read-only and say which stage you would suggest and why (validatability
guard included); ask nothing else, store nothing, post nothing. Stop there.

---

> **FAKE ticket guard.** If `python3 .agents/scripts/kdb.py state <CODE>` prints `fake`: the comment can still be written and
> saved locally (§1–§7), but §8 never publishes: no `sync-run … comment`, no `clickup-cli`; the form offers only "Modify" / "Done".
> A caller that chains this skill only to publish (deploy-*) skips it entirely.

## 1. Determine the ticket (session first — do NOT touch any comment history yet)

> **RELEASE MODE**: when followed from `deploy-prod`, **SKIP this step entirely** — there is no ticket. Go straight to
> §3 (content questions) using the release context the chain provides.

- Use the ticket printed above and state `Adopted ticket: <CODE>`; if empty, `Adopted ticket:` from the session
  context. When followed from another skill nothing is printed above: the ticket is the caller's (already resolved).
- If neither gives a ticket: ask with `AskUserQuestion` (options from `python3 .agents/scripts/kdb.py list`):
  - **If exactly ONE ticket exists**: offer it as the suggested option, but ALWAYS ask to confirm (they may want a
    different one or create a new one).
  - **If multiple or none exist**: ask the user for the ticket code (free text via "Other") — they may create it WHILE
    the skill is asking. Do NOT proceed without an explicit ticket.
  - **Wait for the user's answer. Do NOT proceed to §2 until the ticket is explicitly confirmed.** Never
    `ticket-session.py set` (it means nothing in Claude); keep the ticket in the conversation.
- `python3 .agents/scripts/kdb.py ensure <CODE>` must succeed; otherwise ABORT and tell the user to create the ticket
  (`/ticket-create`).
- **At this stage, review ONLY tickets. Do NOT list or read any comments** — the history (§2) is read ONLY for the
  confirmed ticket. Reading other tickets' comment histories is wrong: they are irrelevant.
- Do NOT ask the content questions yet (§3) — they come AFTER the ticket is confirmed and its history has been read.

## 2. Read the history for THAT ticket (only after §1)

> **RELEASE MODE**: **SKIP this step entirely** — there is no ticket and no comment history.

Scope the history to the CONFIRMED ticket only — never read comments of other tickets:

- List previous comments: `python3 .agents/scripts/kdb.py ls <CODE> --kind comment` (only the confirmed `<CODE>`).
- Read the LATEST comment (chronological by name date): `python3 .agents/scripts/kdb.py get <CODE> comments/<name>`.
- If a comment already covers the exact same stage + content: inform the user and DO NOT duplicate it — suggest a new
  document with the incrementing suffix (`<YYYY-MM-DD>-2.md`) instead of reusing the existing one.
- If no previous comments exist, this is the first comment — no continuity needed.
- Also read `python3 .agents/scripts/kdb.py get <CODE> ticket.md` (needed for §3 stage inference and §4).

## 3. Content question round (ALWAYS)

With the ticket and its history known, ask ALL of the following. NEVER answer them yourself and NEVER generate the
comment until every question has an explicit answer. `AskUserQuestion` holds at most 4 questions per form, so ask them
in TWO consecutive forms (A then B), skipping the pre-answered ones when chained:

**Form A**
1. **Context / goal** (always; free text via "Other", offer 2-3 suggestions fitting the situation) — what the comment
   must achieve: who/what triggered it and what to convey. Examples: *"reply to John asking 'how's it going?'"*,
   *"announce that the work is in `dev`"*, *"report a blocker"*. (A **QA request** belongs to the **IOP** stage only —
   QA happens in IOP, never in `dev`.) → This anchors the whole comment: a conversational reply is concise and direct
   (no heavy structure); a status/announcement uses the structured format below. Do NOT write generic filler.
2. **Stage** — `kickoff` | `progress` | `verification` | `wrap-up`. Suggest the inference from the ticket's `Status`
   field (e.g. `in progress` → `progress`) but let the user confirm/override it. **Before suggesting `verification`,
   apply the validatability guard** (data/config/another ticket/external): if any blocker exists, suggest `progress`
   and say why.
3. **Technical detail level** (always):
   - **High-level**: no commands, no file paths, no metrics. Business/status language only.
   - **With technical detail**: include verification commands (e.g. `npx tsc --noEmit`), specific files, metrics —
     ONLY what adds value for the audience.
4. **Testing info** (always):
   - **Information only**: the comment reports without test instructions.
   - **Include testing info**: adds, right below the stage label, one line: `**Available for testing:** <environment>`.

**Form B**
5. **Environment** (always — for both answers of question 4, it is used in the text too) — **`iop`**, **`dev`**,
   **`staging`**, **`production`**, **`No aplica`** (more than 4 options: offer `iop` / `dev` / `No aplica` and the
   rest via "Other", or group them). **`iop`** means the sandbox (append the skill test) — **NEVER include the branch**: ClickUp has no Azure
   DevOps integration, so branch names are meaningless to the team.
   - **`No aplica` is ALWAYS a valid answer**: many comments are NOT environment-specific (e.g. the **kickoff**, a
     **close reason**, or other extra notes) → with `No aplica`, do NOT add the `**Available for testing:**` line.
   - **EXCEPTION — chained from `deploy-dev`**: the environment is **`dev`** (pre-answered) and the **URL question is
     SKIPPED** (dev has no per-user URL). Do not offer `iop` there and never mention the IOP sandbox in the comment.
6. **URL** (only when the environment is `iop`) — **`web-ui` (Recommended)**, **`api`**, **`ai-api`**, **`all`**, or
   **`None`** (not always needed; depends on the context), reading the global hosts from `.agents/iop/env.json`
   (`hosts.web`, `hosts.api`, `hosts.aix-ai-api`). Format: `iop — <URL>`.
7. **Voice / who is responding** (always):
   - **Singular — I (Recommended)**: the comment is written in the user's own voice.
   - **Team — We**: the comment speaks on behalf of a team ("We" / "our" / "us"). Only used when the user explicitly
     says the reply represents a team.
   - **Custom**: the user specifies the exact voice/person to use (free text via "Other").
   Default to **Singular — I** unless the user explicitly chooses otherwise.
8. **Mentions** (always):
   - **Default mentions (Recommended)** — `@Juan Cetrangolo @Kevin Gonzalez` (the ticket's stakeholders).
   - **No mentions** — the comment ends with its content.
   - **Modify the mention** — free text (via "Other") saying what to change (e.g. "Remove Kevin", "Add Melisa Dancourt
     and Rafael S"). Apply the change to the default list and use the result.
   - The mentions go at the END of the comment, after a blank line — NEVER inside the body, NEVER in backticks.

**If the user dismisses or does not answer any question: STOP and re-ask. NEVER generate the comment with guesses or
defaults.** If the form cannot render, ask the questions in plain chat text and wait for typed answers.

## 4. Extract data

- From the ticket record: code, status, requested-by, links, affected URL, related plan.
- **IMAGES — use the context text only**: the ticket may reference images (e.g. `assets/image_2.png`). Never read or
  inspect the image files. Use ONLY the stored context: `python3 .agents/scripts/kdb.py get <CODE> assets/<basename>.context.md`.
  If an image has no context, ignore the image entirely (never create one).
- From the history (§2): what was already announced (do not repeat; reference it: "as noted previously...").

## 5. Generate the comment

The comment is driven by the **context/goal** (question 1). Two shapes:

**A) Conversational reply** (e.g. answering "how's it going?") — concise and direct, no heavy structure. Answer the
question asked, state the current status in 1-2 sentences, and what is pending. Optionally the testing line.

**B) Structured update** (kickoff/progress/verification/wrap-up):

```markdown
**<Stage label>**          (e.g. "Progress update", "Verification", "Wrap-up")
[**Available for testing:** <environment>]   ← ONLY when the user chose "Include testing info"

**What was done / What I am doing:** <2-4 bullets or short paragraph — the DELTA since the last comment>
[**Verification:** <technical indications>]   ← ONLY when the user chose "With technical detail" (question 3)
[**Pending / Next steps:** <bullets>]   ← OPTIONAL: omit when there is nothing the audience must know
[**Reference:** <PR URL / ticket link>]   ← ONLY when the user provides one — NEVER branch names, NEVER local paths

<mentions>   ← ONLY when the user chose mentions (e.g. "@Juan Cetrangolo @Kevin Gonzalez"), after a blank line
```

**Mentions**: append a blank line + the mentions at the END of the comment (after all content, including the Reference
line). NEVER inside the body, NEVER in backticks. The mentions are the LAST line of the comment.

**C) RELEASE MODE** (followed from `deploy-prod` — no ticket): use this EXACT structure. The stage label MUST be
explicit — a bare `Verification` is not enough, it must say what is being verified:

```markdown
**Verification of the Dev → Production merge**

**Ready for review — not approved yet:** <one sentence: the release branch and its PRs target `production`>

**What was done:** <2-4 sentences: branch created from `dev`, current `production` merged in, release
gate run per repo, clean/conflict note, what the release covers (tickets + other teams' work)>

**Rollback checkpoints:** <one sentence: the checkpoint tag name and that it is the same in all
repos>. The technical reasons, briefly:
- <why the checkpoint exists, 3 bullets maximum, plain language>

**Please review the PRs** (`release/<date>` → `production`):
- <repo>: <PR URL>
- <repo>: <PR URL>

**Next step:** <one sentence: once validated and approved, the PRs are merged into `production`>
```

Release-mode rules:
- **Stage label**: ALWAYS `**Verification of the Dev → Production merge**` — never a bare `Verification`, never
  `Progress`, never `Wrap-up`.
- **"Ready for review — not approved yet"** is mandatory: the PRs are awaiting review, not approved.
- **PR URL slots**: one per repo that got a PR (the chain provides the repo list); leave `<PR URL>` placeholders — NEVER
  invent URLs and NEVER name branches as if they were links.
- **Rollback checkpoints**: include the technical reasons the user asked for — short, plain language, no jargon.
- **No QA request**: QA is IOP-only, before `dev`; the release already passed it.
- **No IOP mention**: the sandbox is out of place in a release comment.
- **Next step** states the merge happens AFTER approval — never claim the release is already in `production`.

Rules:
- English only. 1,500-2,500 characters (soft limit).
- **FIRST-PERSON SINGULAR BY DEFAULT — the comment is written BY THE USER, acting alone**, unless the user chose
  otherwise in question 7 (Voice). "Singular — I": "I" / "me" / "my". Only **Team — We** uses "We" / "our" / "us";
  **Custom** follows exactly the voice they specified. Never assume a plural/team voice on your own.
- **The comment MUST respond to the context/goal** (question 1): answer directly. No sections or filler the context
  does not call for.
- **Technical detail level** (question 3): when "High-level", NEVER include commands (`npx tsc --noEmit`, etc.), file
  paths, metrics, tool names or jargon — no "typecheck", "test suite", "RTK", permission keys, etc. Say it in business
  language instead ("quality checks passed"). When "With technical detail", include them only where they add value.
- **Information only means NO instructions**: the comment must NOT contain testing steps or how-to-test instructions.
  A context like "ready for QA" is announced as a single sentence ("ready to be reviewed and tested by the team") with
  no steps. **BUT the environment (question 5) is still used**: if the user answered a real environment (NOT
  `No aplica`), mention it in the announcement as a plain statement (e.g. "...tested by the team in the **dev**
  environment"). It is the "Available for testing:" line that is omitted, not the environment itself.
- **The key announcement goes FIRST**: the section that carries the context/goal (e.g. `**Ready for QA:**`) is placed
  right after the stage label — never buried at the end. Supporting detail (`**What was done:**`,
  `**Pending / Next steps:**`) follows below.
- **Reference**: include the `**Reference:**` line ONLY when the user provides a PR URL or ticket link. NEVER branch
  names and NEVER local file paths.
- **Do NOT include the ticket title, code, summary, or description** — the comment is posted inside the ticket.
- **NEVER reference local file paths (`.agents/...`, `/home/...`) in comments** — the team cannot see them and they
  leak internal workspace structure. Reference branches, commit hashes, PR URLs, or ticket links instead.
- Document what was done AND what is pending. **Exception — chained from `deploy-dev`**: there is no pending
  merge/pipeline to report (the work is in `dev`); list only real pending items the user owns, or omit the section.
- Do not repeat content from previous comments — reference it.
- If the stage is still unknown after the question round and the user did not answer, re-ask — do NOT default to
  `progress`.
- **STAGE ↔ COMPLETION CONSISTENCY — the comment MUST NOT contradict the chosen stage** (reflect exactly what the user
  answered; never infer completion on your own):
  - `kickoff` = work is STARTING (plan/approach only — nothing is done yet).
  - `progress` = IN PROGRESS, **NOT complete** — NEVER state it is finished/done. Only what is done SO FAR and what is
    pending. "complete", "completed", "finished", "ready", "done" about the implementation are FORBIDDEN here unless
    the user explicitly said so.
  - `verification` / `wrap-up` = ready or finished — but ONLY claim what the user actually confirmed; if the user still
    reports a blocker or pending QA, keep the not-done framing.
  - **Before saving, re-read the comment and confirm the completion claims match the stage.** If the context/goal is
    "report a blocker" or "ask for QA", frame it as work in progress pending those steps — never as finished.
- **Testing line placement**: with "Include testing info" AND a real environment (NOT `No aplica`), the
  `**Available for testing:**` line goes IMMEDIATELY below the stage label (one blank line), before any other content.
  With "Information only" OR `No aplica`, omit the line entirely — nothing else changes.
- **Validatability before `verification`**: never generate a `verification` comment or an `**Available for testing:**`
  line when the ticket depends on data, config, another ticket or an external party that is not ready. Use `progress`
  ("code done, waiting on <dependency>") instead. A false "available for testing" is worse than a "waiting on X" note.
- **Testing values**: `iop` = the sandbox, with the URL of question 6 (`iop — <URL>`, or no URL with `None`). NEVER
  include a branch name and NEVER infer anything from git. **Chained from `deploy-dev`**: the environment is `dev` and
  the URL question does NOT apply.

## 6. Save

> **RELEASE MODE**: the numbered items below are replaced by this (`<date>` = `date +%Y-%m-%d`): store it as the DB document `comment.md` of the release
> record `REL-<YYYYMMDD>` (`kdb.py put … --base-rev $(kdb.py rev …)`; a re-run is a new revision, nothing is lost) —
> NOT in a real ticket — and SKIP item 5 (the `## Work log` append: there is no real ticket).

1. Write the comment to a temp file `/tmp/aix-comment-<CODE>.md`.
2. Name: `comments/<YYYY-MM-DD>.md` (`<YYYY-MM-DD>` = today: the date printed above, or — when followed from another
   skill, where nothing is printed — the output of `date +%Y-%m-%d`; never guess it).
3. **If a comment for the same date already exists (`kdb.py ls <CODE> --kind comment`): do NOT overwrite it and do
   NOT edit it.** Use a NEW name with an incrementing suffix: `<YYYY-MM-DD>-2.md`, `<YYYY-MM-DD>-3.md`, etc. Each
   comment is a separate historical record — never merged or replaced. Store it:
   ```bash
   python3 .agents/scripts/kdb.py put <CODE> comments/<name> --file /tmp/aix-comment-<CODE>.md --base-rev 0 --note "ticket-write-comment"
   ```
   Exit 6 = the name was taken meanwhile → take the next free suffix. Tell the user the stored name.
4. The comment history lives in the ticket's `comments/`; the ticket's `## Work log` gets a reference entry (item 5).
   The `## Fields` block is never modified.
5. **Append the work-log reference to the ticket** — at the END of the `## Work log` section of `ticket.md` (after the
   last entry, with a blank line between entries), in EXACTLY this format (`<developer name>` = the `name` of `python3 .agents/scripts/workspace.py identity get`; if it is not saved, use the IOP MCP `whoami` name and save it with `identity set`):

   ```markdown
   - <developer name> (Yo)
     <D> de <mes abrev>. a las <H:MM> <am|pm>

     .agents/tickets/<CODE>/comments/<saved-name>.md
   ```

   - `<saved-name>.md` = the ACTUAL name stored above (including any `-2`/`-3` suffix). The path format is kept as-is
     (the document itself lives in the DB).
   - Date/time = the current local date/time in Spanish (`date`): `<D> de <mes abrev>. a las <H:MM> <am|pm>` (e.g.
     `24 de ago. a las 12:50 pm`). Spanish month abbreviations: ene, feb, mar, abr, may, jun, jul, ago, sep, oct, nov,
     dic. 12-hour time with am/pm.
   - **The heading may have a suffix**: usually `## Work log (reference only — the actual history lives in
     \`comments/\`)`. Match it by PREFIX (`## Work log`), never by exact equality. The section ends at the next `## `
     heading (or the end of the document). If no such section exists, CREATE `## Work log` at the END of `ticket.md`.
   - Never modify the `## Fields` block or any existing work-log entry — only append.
   - Write it: `N=$(python3 .agents/scripts/kdb.py rev <CODE> ticket.md)`,
     `python3 .agents/scripts/kdb.py get <CODE> ticket.md > /tmp/aix-ticket-<CODE>.md`, insert the entry, then
     `python3 .agents/scripts/kdb.py put <CODE> ticket.md --file /tmp/aix-ticket-<CODE>.md --base-rev <N> --note "ticket-write-comment"`
     (exit 6 = CONFLICT → re-read, re-apply, retry).
   - **VERIFY (MANDATORY)**: `python3 .agents/scripts/kdb.py get <CODE> ticket.md | grep -F "comments/<saved-name>.md"`.
     If it is NOT found → append it again (or fix the section) and re-check. If it still fails, WARN in the report but
     keep the comment document (it is the primary artifact). NEVER end with the comment unreferenced in `ticket.md`.

## 7. Report (in the user's language)

- The stored comment name.
- Stage used and how it was determined.
- Length in characters.
- What came from the history vs. what is new.
- Work-log reference appended to `ticket.md`.
- The result of §8 (posted / dry-run preview / kept local only).

## 8. Validation loop — publish or modify (form)

The comment document is the source of truth and is already stored (§6). Now loop until the user approves it.

> **THE COMMENT IS PRESENTED IN ENGLISH (VERBATIM), NEVER TRANSLATED.** The chat follows the user's language, but the comment is an
> ENGLISH artifact — show it EXACTLY as stored, never translated. The user validates the exact English text that will
> be posted.
>
> **PRESENTATION (USER DECISION 2026-12-15 — the ONLY format that worked; earlier variants are withdrawn):** the FULL
> comment, verbatim, goes INSIDE the form's `question` text (the dialog renders it whole; text written in the chat
> before the form is hidden/collapsed and a `preview` is truncated). Layout of the `question`:
> `Comentario para ClickUp (<CODE>):\n\n<the full comment>\n\n¿Lo publico o lo modifico?`. Also write it in the chat
> (fenced block) right before the form. NEVER `preview`, NEVER a summary, NEVER "see above". After every
> modification, the new full text goes the same way.

> **THIS FORM IS INDEPENDENT OF §3.** The content questions were already answered — do NOT re-ask them here. This is a
> SEPARATE `AskUserQuestion`, shown AFTER the comment is generated and stored, with exactly TWO options and **NO
> default** (no "(Recommended)"; the user MUST choose; a skipped/dismissed form means "keep local").

1. **Show the form** (the full comment inside its `question` text, see PRESENTATION) with exactly two options (NO
   default, NO `preview`):
   - **Publicar comentario** — post the comment to ClickUp now (confirm-gated, `--yes`).
   - **Modificar** — the user writes what to change (free text, via "Other" or the option's notes); regenerate the
     comment (§5) applying the changes, OVERWRITE the same comment document (a refinement of the same comment, not a
     new one: `kdb.py put <CODE> comments/<saved-name> --file … --base-rev <its current rev>`), and show the text +
     the form again.

2. **If "Publicar comentario"**:
   ```bash
   python3 .agents/scripts/kdb.py sync-run <CODE> comment --text @.agents/tickets/<CODE>/comments/<saved-name>.md --yes
   ```
   (the `@` path is resolved inside the temporary copy that `sync-run` builds from the DB.)
   - Report the result (`COMMENTED <CODE>` or the exact error). Exit the loop.
   - **MARKDOWN IS MANDATORY**: the script publishes with `--markdown` (rendered). NEVER publish the comment with a raw
     `clickup-cli comment create` without `--markdown` — the markdown would be literal (`**Kickoff**` instead of
     **Kickoff**). If you ever need to recreate a comment manually, ALWAYS pass `--markdown`.
   - **VERIFY (MANDATORY — never skip)**: after publishing, re-read the comment and confirm the markdown is rendered
     (the `comment` blocks must NOT contain literal `**` markers):
     ```bash
     clickup-cli comment list --task <CODE> --output json | jq -r '.[0].comment[]? | .text // ""' | grep -c '\*\*'
     ```
     If it returns > 0 → the markdown is literal: delete the comment and recreate it with `--markdown`. NEVER end with
     a literal-markdown comment.

3. **If "Modificar"**: read the user's changes, regenerate (§5), OVERWRITE the same comment document (do NOT create a
   new one — the work-log reference already points to it), and show the text + the form again (back to item 1).

4. **If the user dismisses or skips the form**: STOP the loop — the comment stays local only (the user pastes it into
   ClickUp manually). Never post on your own initiative.

**RELEASE MODE**: there is no ticket — skip the loop; store it as the DB document `comment.md` of `REL-<YYYYMMDD>` and report that the release
comment stays local.

Delete the `/tmp/aix-comment-<CODE>.md` and `/tmp/aix-ticket-<CODE>.md` temp files at the end.

# IMPORTANT
- Run inside the workspace root (`.agents/` lives there).
- **RELEASE MODE exception (followed from `deploy-prod`)**: there is NO ticket — skip §1 and §2; the ticket-only rules
  below do NOT apply. Save as the DB document `comment.md` of `REL-<YYYYMMDD>` and skip the `## Work log` append.
- **Session ticket first**; `AskUserQuestion` is the FALLBACK, used ONLY when no ticket is bound.
- **The questions are asked with `AskUserQuestion` and the user answers there. If the form cannot render, ask in plain
  chat text and wait for typed answers — NEVER answer the questions yourself.**
- **There is NO default ticket and NO default content: if no ticket is bound AND the user dismisses or skips a
  question, STOP and re-ask. Never generate with guesses or defaults.**
- **The comment history is NEVER read before the ticket is confirmed**, and never for other tickets.
- If the ticket does not exist (`kdb.py ensure` fails): ABORT and ask the user to create it (`/ticket-create`).
- If no previous comments exist, this is the first comment — no continuity needed.
- **The comment is ALWAYS in English** and is presented in English (verbatim), NEVER translated.
- **The ClickUp post (§8) is NEVER automatic**: it requires the user's explicit "Publicar comentario" choice, and the
  script itself refuses without `--yes` (`exit 5`). The stored document remains the source of truth, so a
  skipped/failed post never blocks the skill.
