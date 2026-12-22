---
name: plan-analyze
description: Generate a codebase-grounded, decision-complete implementation plan for the adopted ticket (stored in the ticket's DB record as plan.md, with a **Created:** header). Runs a viability gate first; every earlier plan stays available as an older revision. Use it when a ticket needs a new or revised plan (e.g. after new ClickUp feedback).
argument-hint: "[CODE] [plan-only]"
model: claude-opus-5-5
effort: high
disable-model-invocation: true
---

# plan-analyze — implementation plan for a ticket

Ticket resolved at load: !`python3 .agents/scripts/ticket-session.py get 2>/dev/null`
Arguments: $ARGUMENTS

Generates a detailed plan for the ticket, based on its instance (summary, status, affected URL, new
comments) and grounded in the ACTUAL repo code — never invented paths. The plan is saved as the document
`plan.md` of the ticket's record in the knowledge DB (every earlier version is kept as a revision; there are
no markdown files); the ticket's `Related plan` field points to it. Ticket content is read/written ONLY with
`python3 .agents/scripts/kdb.py get|put|rev|ls <CODE> <name>` — never with Read/Edit on `.agents/tickets/` files. GOAL: a
decision-complete plan (files, patterns, verification) ready for `plan-run` or `ticket-prepare`.

Rules that always apply:
- **Language**: chat in the user's language; the plan and every file written in ENGLISH. Never Spanish in outputs.
- **PROHIBITED**: modifying application code, creating PRs or commits, any git mutation. The ONLY documents
  written are `plan.md` (a new revision, §6) and the `Related plan` line of `ticket.md` (no other field);
  nothing is written as a file. The ONLY ClickUp write is the status change in §3.
- **Plan-only mode**: if `$ARGUMENTS` contains `plan-only`, do §1, §2 and §4–§5 reading only, write
  NOTHING (no plan, no `ticket.md` edit, no ClickUp), and report in the user's language what the
  plan would contain (findings, files, risks, decisions). Stop there.
- Never answer a question yourself; if `AskUserQuestion` is dismissed or skipped, STOP and re-ask. No
  default choices, no guesses.

## 1. Ticket

- Use the ticket printed above; if empty, `Adopted ticket:` from the session context; if neither, ask
  with `AskUserQuestion` (list them with `python3 .agents/scripts/kdb.py list`; never guess; do NOT call
  `ticket-session.py set`).
- If `$ARGUMENTS` has a `<CODE>` that differs from the bound ticket, STOP: tell the user to open it
  with `aix <CODE>`.
- `python3 .agents/scripts/kdb.py ensure <CODE>` must succeed (it moves the ticket into the DB the first
  time it is used; the session hook normally did it already); otherwise ABORT and tell the user to run
  `/ticket-create` first.
- State `Adopted ticket: <CODE>` in the reply. Read `ticket.md`, the current `plan.md` (if any)
  and the latest comment with `kdb.py get <CODE> <name>` (`kdb.py browse comments --last`) — the newest
  comments usually drive a re-plan.
- If `Related plan` already points to an existing `plan.md`, ask with `AskUserQuestion` whether to
  **Regenerate** (old plan goes to history, §6) or **Keep it** (STOP). Never duplicate silently.
  (If the user's request already clearly says to re-plan from new feedback, still confirm in one form.)

## 2. Viability gate (MANDATORY, before any planning)

Read `ticket.md` (and the code it mentions) and answer HONESTLY:
1. **Does it make sense?** Coherent, not contradictory, not already implemented, no impossible assumptions.
2. **Is it viable?** Feasible with the current stack/repos; no external blocker.
3. **Can it be solved with CODE ONLY?** No manual infra ops, external-service configuration,
   third-party approvals or other non-code operations.

If ANY answer is NO → output **`No`** + a short, concrete reason and STOP. Do NOT create/overwrite
`plan.md` (no plan, no status change). If ALL are YES, continue.

Before planning, follow the `--ticket` procedure of `.claude/skills/knowledge-view/SKILL.md` for this ticket (Read it and run it
inline): what calls, documents and notes already said about this work — found by meaning, not by the ticket code — (decisions,
expectations, blockers, owners) is input for §4–§5; cite it in the plan when it changes the approach.

## 3. Mark the ticket as investigating (no question — running the skill authorizes it)

Skipped in `plan-only`. Once the viability gate passes, set the status directly (typing `/plan-analyze` IS the
user's authorization; do NOT ask):

```bash
python3 .agents/scripts/kdb.py sync-run <CODE> set-status investigating --if-status "backlog,waiting for triage,planning" --yes
```

- `--if-status` guards against regressing a ticket already in progress or further: it prints `SKIP` then; report it.
- It updates ClickUp and the stored Status of the ticket. A failure (auth/network; exit 3 → relay the
  `clickup-cli setup` instruction) is reported but does not block planning.

## 4. Explore the codebase (mandatory — ground the plan in real code)

In the affected repo(s) (`web-ui`, `app-api`, `aix-ai-api`; for ticket work use the worktrees
`.agents/tickets/<CODE>/code/<repo>/`):
- Identify the affected area(s) from the summary and the newest comments (frontend / backend / data /
  auth — flag if unknown).
- Find the relevant modules/files/patterns: app-api — controllers, services, DTOs, schemas, guards;
  web-ui — pages, components, redux services (RTK), RBAC catalog; aix-ai-api — routers, services, models.
- Verify what ALREADY EXISTS vs. what must be built: endpoints, mutations, permissions, components,
  state, tests.
- Use the `codegraph` MCP for TS/TSX symbol/caller/dependency questions; Grep for Python and non-code.
  Delegate wide cross-layer reads to the `explorer` agent (`Agent` tool, several in parallel when
  independent) to keep this context small; read the key reference files yourself.
- Record real paths and `file:line` references.
- **IMAGES — `.context.md` only**: never Read/inspect image files. For each referenced image
  (e.g. `assets/image_2.png`) use ONLY its context text, stored in the DB: `kdb.py get <CODE>
  assets/image_2.png.context.md` (`kdb.py browse attachments --list` shows which images have one). An image
  without a context is not needed any more: ignore it entirely and NEVER create a context for it.

## 5. Generate the plan

Follow `.agents/templates/plan.md`:
1. **Objective** — what the feature does and for whom.
2. **Analysis findings** — table of what exists vs. what's missing, with real `file:line` references
   (reuse existing endpoints/patterns).
3. **Design decisions** — confirmed/assumed choices with rationale.
4. **Files to modify** — exact paths and what changes in each.
5. **Implementation details** — code sketches: state, handlers, views, key snippets.
6. **Why automatic refresh works** — `providesTags`/`invalidatesTags` when RTK is involved.
7. **Verification** — commands (heavy ones as the exact `safe-run.py` command for the orchestrator) +
   manual QA steps per entry point (from the ticket's affected URL).
8. **Out of scope** — explicit DO NOTs (keep the plan minimal).
9. **Change summary** — table + rough estimate (files/lines, risk).

Rules: English only; ~250 LOC ceiling per file; no `as any` / `@ts-ignore` / `# noqa` /
`// eslint-disable`; reference ONLY real files found in §4 — never invent paths, endpoints or
permissions. Follow `.agents/rules/code-style-guide.md`, `lint-policy.md`, `quality-standards.md`.
The header block MUST include `**Created:** <YYYY-MM-DD HH:MM>` (current date/time, from `date`).

## 6. Save (skipped in `plan-only`)

The DB keeps every earlier plan as an older revision of `plan.md`: nothing is moved or renamed.
1. `python3 .agents/scripts/kdb.py rev <CODE> plan.md` → N (0 if there is no plan yet).
2. Write the new plan text to a temp file (Write tool, e.g. `/tmp/aix-plan-<CODE>.md`), then
   `python3 .agents/scripts/kdb.py put <CODE> plan.md --file /tmp/aix-plan-<CODE>.md --base-rev N --note "<why: e.g. regenerated after <feedback>>"`.
   Exit 6 = CONFLICT (the plan changed meanwhile): re-read it, reconcile and repeat; never overwrite blindly.
3. Set the `Related plan` field of `ticket.md` to `plan.md`: `get <CODE> ticket.md` into a temp file, change ONLY
   that line (Edit on the temp file), then `put <CODE> ticket.md --file <temp> --base-rev <current rev of ticket.md>`.
4. Delete your temp files.

## 7. Report (in the user's language)

Saved as revision N of the ticket's plan (the user reads it with `/ticket-plans`, the history with `/ticket-plans --list`) ·
summary of findings (what exists vs. what's missing) · decisions that need the user (behaviour only) ·
whether the ClickUp status was changed · reminder that `/ticket-prepare` reads reference plans from the stored plans of the tickets.
