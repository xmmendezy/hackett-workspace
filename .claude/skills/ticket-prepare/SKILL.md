---
name: ticket-prepare
description: Estimates ClickUp metadata (sprint points + estimated time) for the adopted ticket from its record, with optional plan/commits context, saves the values into the ticket's record in the DB, pushes status + points + time to ClickUp (status only when it is still to-do/investigating), offers the confirm-gated full push, and chains the kickoff comment (ticket-write-comment).
argument-hint: "[CODE] [plan-only]"
disable-model-invocation: true
---

# ticket-prepare — sprint points + estimated time

Ticket resolved at load: !`python3 .agents/scripts/ticket-session.py get 2>/dev/null`
Today: !`date +%Y-%m-%d`
Arguments: $ARGUMENTS

Estimates the ClickUp metadata for a ticket — **sprint points** and **estimated time** — based on the ticket's scope
(summary, related plan, and commits/diff when provided). The values are **saved into the ticket's record**
(`ticket.md` in the knowledge DB) and shown in chat, ready to paste into ClickUp. Optionally, they can be **pushed to
ClickUp** behind an explicit confirmation (§6).

> **🌐 LANGUAGE: all output MUST be in ENGLISH** (the chat follows the user's language).
> **🎯 GOAL: give the user the two values + a short justification, ready to paste.**

**🚩 PROHIBITED**: do NOT call ClickUp APIs directly. This skill writes the ticket's record (its `Sprint points` /
`Estimated time` fields and the `Status` field via §5.5); the ONLY other writes are made by the CHAINED
`ticket-write-comment` step (§7: the comment document + the work-log entry). The ClickUp writes are: the status/points/
time push in §5.5 (`kdb.py sync-run <CODE> push`) and the confirm-gated `push` in §6 — never run a real push without
the user's explicit confirmation (`--yes`) where §6 requires it, and never run a real push while verifying (use
`--dry-run`). Chat output for everything else.

Storage: ticket documents live in the knowledge DB — read/write them ONLY with
`python3 .agents/scripts/kdb.py get|put|rev|ls|sync-run <CODE> …` through temp files in `/tmp`; never Read/Edit
`.agents/tickets/**/*.md`. ClickUp goes ONLY through `kdb.py sync-run` (never `ticket-sync.py` directly).

**`plan-only`** in `$ARGUMENTS`: do §1–§3 reading only and report in the user's language the values you WOULD estimate (and the mode:
full / preliminary); ask nothing beyond §1, store nothing, push nothing, no comment. Stop there.

---

> **FAKE ticket guard.** If `python3 .agents/scripts/kdb.py state <CODE>` prints `fake`: sprint points and the estimated time
> make no sense without ClickUp. STOP — do not estimate, do not run §5.5/§6 (no `sync-run`, no `clickup-cli`) and skip the
> kickoff comment of §7. Tell the user, in their language; do nothing else.

## 1. Determine inputs (session memory first; the form is the fallback)

**Round 1 — ticket (session memory first)**:
- Use the ticket printed above and state `Adopted ticket: <CODE>` — do NOT ask. If empty, use `Adopted ticket:` from
  the session context.
- If neither is available, the session does not know the ticket — ask with `AskUserQuestion`:
  - List existing tickets: `python3 .agents/scripts/kdb.py list --location open`.
  - **If exactly ONE ticket exists**: offer it as the suggested option, but ALWAYS ask to confirm (they may want a
    different one or create a new one).
  - **If multiple or none exist**: ask the user for the ticket code (free text) — they may create it WHILE the skill
    is asking. Do NOT proceed without an explicit ticket.
  - Never call `ticket-session.py set`; keep the ticket in the conversation.
- A `<CODE>` in `$ARGUMENTS` that differs from the bound ticket → STOP: tell the user to open it with `aix <CODE>`.
- `python3 .agents/scripts/kdb.py ensure <CODE>` must succeed; otherwise ABORT and ask the user to create the ticket
  (`/ticket-create`).

**Round 2 — optional context** (ALWAYS asked; the user may answer "none" for BOTH):
- **Repo + commit range** (e.g. `web-ui dev..HEAD`, `app-api dev..HEAD`, or `aix-ai-api dev..HEAD`) — only if the user
  provides it; NEVER infer it from git yourself. The range may cover MULTIPLE commits (all of them are analyzed).
- **Plan** — look FIRST at the ticket's `plan.md` (`python3 .agents/scripts/kdb.py rev <CODE> plan.md` ≥ 1 = it
  exists) and at the ticket's `Related plan` field; offer the plan found, otherwise let the user provide one or choose
  "none". If there is no plan yet, the skill falls back to a preliminary estimation (§2b).

**If no ticket is bound AND the user dismisses or does not answer a question: STOP and re-ask. NEVER proceed with
guesses or defaults.**

## 2. Gather scope signals

### 2a. With plan and/or commits

- Ticket: `python3 .agents/scripts/kdb.py get <CODE> ticket.md` — summary, status, affected URL.
- **IMAGES — use the context text only**: the ticket may reference images (e.g. `assets/image_2.png`). Do NOT try to
  read/inspect the image files. Use ONLY the stored context: `python3 .agents/scripts/kdb.py get <CODE>
  assets/<basename>.context.md` (generated by `ticket-analyze-image`). If an image has no context, ignore the image
  entirely.
- Plan (if any): `python3 .agents/scripts/kdb.py get <CODE> plan.md` — it contains the design, files, and verification
  steps that define the scope.
- Commits/diff (if a repo + range is given — analyzes ALL commits in the range):
  ```bash
  git -C <repo> log --oneline <range>      # every commit in the range
  ```
  ```bash
  git -C <repo> diff --stat <range>         # aggregate stat of the whole range
  ```
  Record: number of commits, files changed, rough lines added. If the range resolves empty (e.g. HEAD IS the branch
  tip), use the branch's own commits (`git log --oneline -N` / the feature commits) and say so transparently.

### 2b. Preliminary mode (no plan AND no commits — they do not exist yet)

- Read ONLY the ticket: title, summary, status, affected URL, requested-by.
- Build an **initial plan IN MEMORY** (NOT saved anywhere) to make the estimate concrete:
  - **What the feature is** (1-2 lines from the summary).
  - **Affected areas** (frontend / backend / data / auth — reasoned from the summary; flag if unknown).
  - **Assumed scope**: minimum viable implementation steps (e.g. UI + endpoint reuse + RBAC + refresh), and the
    OUT-of-scope items to keep it minimal.
  - **Risks/uncertainties** (dependencies on other teams, data migrations, unknown stack).
- The estimate is **preliminary**: the justification MUST flag it as such, and the user is encouraged to re-run the
  skill later with the real plan/commits to refine the values.

## 3. Estimate

**Sprint points (Fibonacci 1, 2, 3, 5, 8, 13) — rate the HUMAN RESIDUAL, not the code size.**

🚩 The agent PLANS + IMPLEMENTS + runs the scoped checks. The points measure the **residual HUMAN work left over**:
validation + manual QA + review. They do NOT measure how big/large the code change is.

🚩 **Breadth / architecture / "touching many files" does NOT raise the points by itself.** If the agent can implement it
from a CLEAR plan, the residual is just validation + QA. Points rise ONLY when the HUMAN must validate/integrate
substantially more (multiple flows/modules, data migrations, cross-repo coordination, behavior you must explore). A
cross-cutting change the agent nails from a plan stays LOW — even if it touches 3 repos.

- Assume the agent is **~5-7x faster than manual**: a ticket that (by hand) felt like "a week / 40h" is typically
  **1-3pt**, NOT 13.
- If a rating rises because it "would be a lot to code by hand" → **it is TOO HIGH; rate lower.**

| Points | Residual HUMAN work (validation + QA) |
|---|---|
| 1 | Trivial: config/docs/one-liner — you glance and merge; no real validation |
| 2 | Small: one clear change; validate one behavior |
| 3 | Medium: a few parts; validate one flow + a few edge cases |
| 5 | Large: several parts; validate/QA a **new flow end-to-end** |
| 8 | XL: integrated validation across **multiple modules + a data migration**; heavier QA/regression |
| 13 | XXL: cross-repo/system validation you cannot fully automate, OR unknown stack/behavior — **rare** |

**Worked example (large case):** a change touching **3 repos with a data migration, already planned**, is usually
**3-5pt** (the agent implements it; you validate the flow + the migration) — NOT 8/13. Its breadth only raises the
points if your validation/integration is genuinely heavy.

**Estimated time (hours) = HUMAN time** (validation + manual QA + review) with the agent doing the implementation — NOT
manual coding hours. Give a RANGE (e.g. `4-6h`); the mapping: 1pt ≈ 0.5-1h · 2pt ≈ 2-4h · 3pt ≈ 4-8h · 5pt ≈ 8-16h ·
8pt ≈ 16-32h · 13pt ≈ 32h+. Adjust **UP** for a novel stack, no tests, or heavy manual QA/regression; **DOWN** for
well-known scope with a solid plan.

**Preliminary estimates**: use the same tables over the in-memory plan (§2b) and add uncertainty to the range (wider
span) — then FLAG it in the justification.

## 4. Output (chat)

```markdown
**Sprint points:** <value> (Fibonacci)
**Estimated time:** <range in hours>
**Mode:** <full | preliminary (no plan/commits)>

**Justification:** (2-4 bullets — what drove the size: files, new logic, tests, risk, stack reuse)
```

## 5. Save into the ticket's record

1. `N=$(python3 .agents/scripts/kdb.py rev <CODE> ticket.md)`; `python3 .agents/scripts/kdb.py get <CODE> ticket.md >
   /tmp/aix-ticket-<CODE>.md`.
2. Replace the values in the `Sprint points` and `Estimated time` fields with the estimated ones (e.g.
   `- **Sprint points:** 2` / `- **Estimated time:** 3-5h`).
3. Do NOT touch any other field or content of the document. Store it:
   `python3 .agents/scripts/kdb.py put <CODE> ticket.md --file /tmp/aix-ticket-<CODE>.md --base-rev <N> --note "ticket-prepare"`
   (exit 6 = CONFLICT → re-read, re-apply, retry).

## 5.5. Push status + points + time to ClickUp

After saving the points/time, push ALL THREE to ClickUp (status → in progress, sprint points, estimated time) so the
team sees the ticket is being worked on:

```bash
python3 .agents/scripts/kdb.py sync-run <CODE> push --if-status "backlog,waiting for triage,planning,investigating" --yes
```

- This writes BOTH ClickUp (`clickup-cli task update --status "in progress"`, `api PUT ... points`, `task set-estimate
  ... time`) and the stored ticket (Status/points/time already saved in §5).
- The `push` command maps local → ClickUp: `to do` → `backlog`, `in progress` → `in progress`, `done` → `complete`;
  points via `api PUT`; estimate via `task set-estimate` (range-aware: takes the first number of e.g. `4-6h` → 4h).
- `--if-status` guards against regressing a ticket already testing/qa or further: it only applies the status change
  when the current ClickUp status is "to do" or "investigating" (points/time are still pushed). Otherwise it prints
  `SKIP status`.
- If the write fails, report it but continue (the status is not blocking).
- **Confirm-gated**: `push` requires `--yes`; ticket-prepare passes it because this is a deliberate workflow step.
  `--dry-run` previews without writing.
- **VERIFY (MANDATORY — never skip)**: after the push, re-read ClickUp and confirm points/time are non-null:
  ```bash
  clickup-cli task get <CODE> --custom-task-id --output json | jq '.[0] | {points, time_estimate}'
  ```
  - If `points` or `time_estimate` is `null` → the push failed: retry the push ONCE, then report the exact error.
    **NEVER end ticket-prepare with points/time only in local** — the whole point of this step is that ClickUp has them.

## 6. Push to ClickUp (confirm-gated — optional)

The values are already saved in §5 (the stored ticket stays the source of truth). Now OFFER to push them to ClickUp —
as an **explicit confirmation**, never automatically:

1. **Ask with `AskUserQuestion`** whether to push the fields to ClickUp now:
   - **Dry-run preview (recommended)** — show what would be written, no real write.
   - **Push now** — a real write, only after this explicit confirmation.
   - **No** — keep the values local only (the user updates ClickUp manually).

   If the user dismisses or skips the question: STOP the push (the values stay local) — never push on your own
   initiative.

2. **Preview / push**:
   ```bash
   # Dry-run first (always safe — no real write):
   python3 .agents/scripts/kdb.py sync-run <CODE> push --dry-run
   # Real push ONLY if the user chose "Push now":
   python3 .agents/scripts/kdb.py sync-run <CODE> push --yes
   ```
   - Without `--yes` (or `--dry-run`) the script REFUSES with `exit 5` — the confirm gate is enforced by the script
     itself, not only by this skill.
   - It reads the `Status` / `Sprint points` / `Estimated time` fields from the stored ticket and writes them to the
     ClickUp task.
   - Exit codes: `0` ok · `2` usage · `3` auth (`clickup-cli setup`) · `4` no ticket · `5` write refused · `6` ClickUp
     error. Report any non-zero exit verbatim; do NOT retry blindly.

3. If the push is skipped or fails, **manual fallback**: tell the user to paste the values into ClickUp by hand (the
   stored ticket already has them).

## 7. Kickoff comment (chained — ALWAYS)

A ticket that has a plan needs a **kickoff comment**. To avoid running two skills, this last step CHAINS the
`ticket-write-comment` skill (`.claude/skills/ticket-write-comment/SKILL.md`) with **stage = `kickoff`** pre-filled. **Run it inline in THIS turn**: `Read` that SKILL.md and execute its steps yourself — NEVER via the `Skill` tool, and NEVER stop to tell the user to type it (see CLAUDE.md §5, "Chained skills").

- Run it NOW, on the SAME ticket (already resolved in §1 via session memory — do NOT re-ask it and do NOT redo its
  ticket lookup).
- Pre-answer its **stage** question as `kickoff`; still ask its remaining questions (context/goal, technical-detail
  level, testing info, voice).
- It writes the comment document `comments/<date>[-n].md` and appends the work-log reference to `ticket.md`.

This is the ONLY chain in this skill: the comment document + the work-log entry are written BY `ticket-write-comment`
(not by this skill), so a single `/ticket-prepare` invocation covers BOTH the estimate and the kickoff comment.

## 8. Reminder (in the user's language)

- The values are now saved in the ticket's record.
- The ClickUp push is **confirm-gated** (§6): if the user accepted it, the values were written to ClickUp; otherwise the
  manual fallback applies (paste them into ClickUp by hand — the stored ticket already has them).
- If the estimate was **preliminary** (no plan/commits): re-run this skill later with the real plan and commit range to
  refine the values.

# IMPORTANT
- Run inside the workspace root (`.agents/` lives there).
- **Ticket memory first**: the ticket printed at load comes BEFORE asking; the form is only the FALLBACK, used ONLY
  when no ticket is bound.
- **The questions are asked with `AskUserQuestion` and the user answers there. If the form cannot render, ask the
  questions in plain chat text and wait for typed answers — NEVER answer the questions yourself.**
- The ONLY document this skill writes ITSELF is the ticket (`Sprint points` / `Estimated time` fields); the chained §7
  (`ticket-write-comment`, kickoff) additionally writes the comment document + the work-log entry.
- **The ClickUp push of §6 is NEVER automatic**: it requires the user's explicit choice in the form, and the script
  itself refuses without `--yes` (`exit 5`). Always offer `--dry-run` first; never run a real §6 `push` on your own
  initiative.
- **ALWAYS end with the chained kickoff comment** (§7): run `ticket-write-comment` with stage `kickoff` on the same
  ticket, so a single `/ticket-prepare` run also covers the kickoff comment.
- If the ticket does not exist: ABORT and ask the user to create it (`/ticket-create`).
- If the estimate is preliminary (no plan, no commits), the justification MUST flag the uncertainty and suggest
  re-running the skill once the plan/commits exist.
