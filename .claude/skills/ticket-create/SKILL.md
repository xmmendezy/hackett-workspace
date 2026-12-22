---
name: ticket-create
description: Creates a ticket (its record in the knowledge DB) by pulling the real ticket from ClickUp (read-only; falls back to free-text content from the user when the pull is unavailable), analyzes the NEW images (main chat, new-only, no re-analyze form; --no-analyze opt-out), and creates the ticket's work branch (<type>/<CODE>) based on origin/dev inside a per-ticket git worktree (.agents/tickets/<CODE>/code/<repo>/) for the repos the developer chooses (all of them when asked), then installs the worktree dependencies.
argument-hint: "[--fake] [--no-analyze] [plan-only]"
disable-model-invocation: true
---

# ticket-create — scaffold a ticket + its worktrees

Ticket resolved at load: !`python3 .agents/scripts/ticket-session.py get 2>/dev/null`
Arguments: $ARGUMENTS

Creates a new ticket: its record (`ticket.md` + pulled comments/attachments) in the knowledge DB, and the ticket's work
branch `<type>/<CODE>` (based on `origin/dev`) **IN A PER-TICKET GIT WORKTREE** at
`.agents/tickets/<CODE>/code/<repo>/` — for the **repos the developer chooses** (only projects present in the workspace, §4). The plan decides
later which of them are actually changed; a repo where nothing is done is simply never pushed (`/deploy-dev` skips repos
without commits). The ticket content is **pulled from ClickUp** (read-only) once the code is known; if the pull is
unavailable (CLI unauthenticated / ticket not found), the user provides the content as free text instead. This skill
does NOT create a plan or comments.

> **🌐 LANGUAGE: ALL generated content MUST be in ENGLISH.** NEVER Spanish in outputs (the chat follows the user's language).

**🚩 PROHIBITED**: NEVER run `git add`, `git commit`, `git push` or `git reset`. Creating the ticket worktree
(`git worktree add --no-track -b <type>/<CODE> origin/dev`) is the ONLY authorized git operation here — it is LOCAL only
(never push; see `.agents/rules/git-branches.md`).

**🚩 THE MAIN REPO CHECKOUT IS NEVER TOUCHED**: the work branch is created and checked out ONLY inside the ticket
worktree. Each main repo (`web-ui/`, `app-api/`, `aix-ai-api/`) stays on its `dev`/`production` branch — it is NEVER
left on `<type>/<CODE>`.

Storage (DB-only tickets): ticket documents live in the knowledge DB (`python3 .agents/scripts/kdb.py …`) and are created
with `kdb.py create`; no markdown file is ever created in the ticket folder; images stay as files in `assets/`.
ClickUp is reached ONLY through `kdb.py sync-run <CODE> pull …` (never `ticket-sync.py` directly).

**`--fake` in `$ARGUMENTS` = a FAKE ticket** (§2b): a local-only ticket for work that has no ClickUp task (a bug hunt
across several tickets, a fix nobody filed). ClickUp is NEVER read or written for it — not even if the user asks.

- **`plan-only`** in `$ARGUMENTS`: do §1 and the §2 existence check only, then report in the user's language what would be created
  (ticket record, the worktrees of the chosen repos and their dependency install); no questions, no pull, no
  worktree, no install. Stop there.

---

## 1. The ticket code (from the session — NO question)

> **🚩 SCOPE — CREATE ONLY**: this skill only ever CREATES a new ticket (or RECOVERS a closed one, §2). It MUST NOT read, inspect, or modify the
> documents of any existing ticket (`ticket.md`, `plan.md`, comments, reviews). The ONLY reads permitted in the entire
> skill are `.agents/templates/ticket.md` (§2) and the existence check (§2). Do NOT infer context from selected text or
> from other tickets.

- The session was opened with `aix <CODE>`, so the code is already bound: use the ticket printed above (`Ticket
  resolved at load`) or `Adopted ticket:` from the session context, and state it. **Do NOT ask for it.**
- Chained from `/ticket-scan`: the code is the one the scan reported.
- If no ticket is bound and no code was given (session not opened with `aix`): STOP and tell the user to open the
  session with `aix <CODE>`. Never guess a code.
- The ticket code applies to ALL paths, the stored record, and the branch names.

## 2. Check existence (recover if closed), then create the record (real: pulled from ClickUp read-only; fake: from the user)

**Existence check first (the DB decides, never the folders)**: `python3 .agents/scripts/kdb.py list --no-refresh` shows
the ticket with its location (`open` / `closed`); also treat an existing `.agents/tickets/<CODE>/` folder as existing.

- **Open ticket exists → ABORT** — inform the user it already exists; never overwrite it.
- **Closed ticket exists (archived by `/ticket-close`) → RECOVER, never "create"**: ask with `AskUserQuestion` (user's
  language, no other question): "Ticket `<CODE>` was closed (archived). Recover it?" — **Yes, recover it** / **No**.
  On **No** → STOP. On **Yes**:
  1. `python3 .agents/scripts/kdb.py reopen <CODE>` (moves the folder back to `.agents/tickets/<CODE>/` and updates the
     DB paths; its documents and images are untouched). If it fails: relay the error and STOP.
  2. SKIP the record creation (it already exists); for a real ticket continue with the ClickUp pull of §2a (read-only,
     refreshes the record) and §3b for the NEW images only (a fake ticket skips both), and §4–§6 as usual. In §4 the work branch usually exists already (locally, or only on
     `origin`): see the branch bullets there; the type (`fix` | `feat`) is the one of that existing branch.
- **No record anywhere → new ticket**: §2a, or §2b when `--fake`. (`--fake` on an existing REAL ticket → STOP: a fake needs a code that is not real.)

## 2a. A REAL ticket (no `--fake`): create the record, then pull it from ClickUp

Create the record in the DB with the skeleton of `.agents/templates/ticket.md` (the `# Ticket:` title and the
`## Fields` / `## Summary` / `## Work log` headings; `Code` = `<CODE>`; `Ticket link` =
`https://app.clickup.com/t/9015896416/<CODE>` — ALWAYS this FULL form, the team id `9015896416` is required): write it to
`/tmp/aix-ticket-<CODE>.md`, then

```bash
python3 .agents/scripts/kdb.py create <CODE> --file /tmp/aix-ticket-<CODE>.md
```

(`CREATED <CODE>`; on any error relay it and STOP. A recovered ticket skips this: its record already exists.)

- **FIRST — try to pull the real ticket from ClickUp** (read-only):
  ```bash
  python3 .agents/scripts/kdb.py sync-run <CODE> pull
  ```
  - It is **read-only** toward ClickUp: it never writes to it.
  - It fills the record from the real task — the `## Summary` (the ClickUp description), the `## Fields` (status, sprint
    points, estimated time), the comments (`comments/<date>.md` + work-log references) and the attachments
    (`assets/`). The last line `-- stored in the DB: …` lists what was stored.
  - The user can still **edit the ticket afterward** — the pull is a starting point, not a lock; local edits are
    preserved until the next pull.
- **NO pasted content**: the content ALWAYS comes from ClickUp through the pull — the user does not paste it. If the
  pull fails (the CLI is unauthenticated → exit `3`, the ticket is not found → exit `4`, or ClickUp errors → exit `6`):
  report the exact error in the user's language (for exit `3`: `clickup-cli setup` is needed), do NOT create the worktrees, and STOP
  (the created record stays; running the skill again finds it open and aborts — continue with `/ticket-sync` once ClickUp works).
- **Never invent content**: only what the pull stored.

## 2b. A FAKE ticket (`--fake`): ask for the context, never touch ClickUp

1. `python3 .agents/scripts/kdb.py fake-check <CODE>` — it must print `OK`. Exit 3 = the code is (or may be) a REAL
   ticket, in the DB or in ClickUp (even one we have not created locally yet), or ClickUp could not be asked: relay the
   reason in the user's language and STOP. A fake ticket may NEVER use a real code.
2. **Ask for the data** with `AskUserQuestion` (user's language). The content is ALWAYS provided by the user — never invent it:
   - **Title** (short) and **context / goal** (free text: what has to be solved and why; the more, the better — this is what
     the plan will be built from).
   - **Type**: `fix` | `feat`.
   - **Related tickets** (optional): real codes whose work this fake ticket covers or investigates (e.g. `AIBL-1368 AIBL-1374`).
     Read each one from the DB (`kdb.py get <OTHER> ticket.md`, its latest plan/comments if useful; an unknown code is
     only reported) and add a `## Related tickets` section with one line each (code, title, one sentence on why it matters).
   - **Requested by** (default: the identity from `workspace.local.json`) and **Affected URL / environment** (optional).
   - NOT asked, because they make no sense without ClickUp: sprint points, estimate, ClickUp link, status flow.
3. Write `/tmp/aix-ticket-<CODE>.md` following `.agents/templates/ticket.md`: `# Ticket: <title>`; Fields with `Code` =
   `<CODE>`, `Status` = `` `to do` ``, `Requested by`, `Affected URL`, `Ticket link` = `N/A (fake, local-only — never sync)`,
   `Sprint points` / `Estimated time` = `n/a`, `Related plan` = `plan.md`; Summary = the context/goal (+ the related-tickets
   section); an empty `## Work log`. Then:
   ```bash
   python3 .agents/scripts/kdb.py create <CODE> --fake --file /tmp/aix-ticket-<CODE>.md
   ```
4. NO ClickUp pull, NO image analysis (§3b), no `sync-run` of any kind. Continue with §4 using the type the user chose.


## 3. Check the pulled record

The pull (§2) populated the record from the real ClickUp task (Summary/Fields/comments/assets) — do NOT overwrite it;
only fill any remaining placeholder (`Sprint points` / `Estimated time` stay as placeholders until `/ticket-prepare`).
The `Ticket link` must be the FULL form `https://app.clickup.com/t/9015896416/<CODE>` (normalize a short link).

## 3a. General knowledge about this ticket

Follow the `--ticket` procedure of `.claude/skills/knowledge-view/SKILL.md` for this ticket (Read it and run it inline): you read
the ticket, scan the stored calls/PDFs/notes and decide by meaning which ones bear on it — calls almost never name the ticket.
Keep the relevant facts for the report (§6): context that existed before the ticket was yours. Read-only except the
`knowledge-link` line for links you are confident about.

## 3b. Analyze new images (delegate to `ticket-analyze-image`)

After the pull, hand the NEW images to the `ticket-analyze-image` skill in its **new-only mode** — do NOT restate its
format or its look-at cycle here; that skill is the single source of truth for the `.context.md` artifact and MUST be
reused as-is.

- **Which images:** the attachments reported as `new attachment …` by THIS pull that are images (png, jpg, jpeg, gif,
  webp, bmp, svg). Follow `.claude/skills/ticket-analyze-image/SKILL.md` (chained: `Read` that SKILL.md and execute its steps inline in THIS turn — never via the `Skill` tool, never ask the user to type it) with `new-only <name> [<name> …]` (names
  as printed, e.g. `assets/image_3.png`); skip its re-analyze form; do NOT ask which ticket — it is `<CODE>`.
- **`--no-analyze` opt-out:** if the user passed `--no-analyze`, skip the call and report the pending list.
- **Degrade, never fail:** if the images cannot be inspected, report "N images pending — run `/ticket-analyze-image`"
  and continue; never fail ticket creation.

`ticket-analyze-image` owns the deliverable (one context text per image); this skill writes nothing else for images.

## 4. Choose the repos, determine the type and create the worktrees

1. **Which repos** (the projects are an open list in `workspace.json`): run `python3 .agents/scripts/workspace.py list --present`.
   - No present project → stop: "run `/workspace-add-project` first".
   - Exactly ONE present project → no question: use it.
   - Several → `AskUserQuestion`, `multiSelect: true`, user's language; FIRST option "All", then one per present project
     (more than 3: group them or ask in the chat). "All" together with names = All; picking none → ask again.
   Only these repos get a worktree. One can be added later with `/ticket-add-project`. The plan decides which repos are
   actually changed; a repo with no work/commits is never pushed (`/deploy-dev` skips repos without commits in `commits.md`).
2. **Determine the type** (`fix` | `feat`) from the ticket content:
   - bug / error / regression / "not working" → `fix`.
   - feature / wishlist / enhancement / new capability → `feat`.
   - Confirm the inferred type with the user via `AskUserQuestion` — NEVER guess.
3. For EACH chosen repo:
   1. **Fetch FIRST (MANDATORY)** — always fetch BEFORE creating the worktree, so the branch is based on the
      up-to-date `dev` (never a stale local ref):
      ```bash
      git -C <repo> fetch origin
      ```
      (On `Authentication failed` run `python3 .agents/scripts/azure-git-auth.py` and retry once —
      `.agents/rules/git-branches.md`.)
   2. **Idempotency check** — if the worktree already exists, SKIP this repo:
      ```bash
      git -C <repo> worktree list
      ```
      If `.agents/tickets/<CODE>/code/<repo>` is already listed, report it and skip (the ticket is already set up for
      that repo).
   3. Check whether the work branch already exists:
      ```bash
      git -C <repo> branch --list <type>/<CODE>
      ```
   4. **Create the work branch IN THE TICKET WORKTREE** (never in the main repo). The work branch must have **NO
      upstream** (`--no-track`) so `git push` creates a NEW remote branch — NEVER push to `origin/dev`:
      - **Branch does not exist** → create it from the freshly fetched `origin/dev`, WITHOUT tracking it:
        ```bash
        git -C <repo> worktree add --no-track -b <type>/<CODE> "$PWD/.agents/tickets/<CODE>/code/<repo>" origin/dev
        ```
      - **Branch already exists locally** → attach the worktree to the EXISTING branch, WITHOUT `-b`, and make sure it
        does NOT track `origin/dev`:
        ```bash
        git -C <repo> worktree add "$PWD/.agents/tickets/<CODE>/code/<repo>" <type>/<CODE>
        git -C "$PWD/.agents/tickets/<CODE>/code/<repo>" branch --unset-upstream 2>/dev/null || true
        ```
      - **Branch exists only on `origin`** (a recovered ticket) → create the local branch from it, WITHOUT tracking:
        `git -C <repo> worktree add --no-track -b <type>/<CODE> "$PWD/.agents/tickets/<CODE>/code/<repo>" origin/<type>/<CODE>`
        (check with `git -C <repo> ls-remote --heads origin <type>/<CODE>`).
      The main repo checkout is NEVER switched: it stays on its `dev`/`production` branch.
4. **Session binding (Claude)**: do NOT run `ticket-session.py set` (sessions are bound by the `aix <CODE>` launcher). The
   ticket stays adopted in this conversation; for the guards and the automatic ticket context the user restarts with
   `aix <CODE>` (§6).
5. NEVER push — the branch stays LOCAL; the user pushes when ready.

## 5. Install the worktree dependencies (MANDATORY)

A fresh worktree has **no** `node_modules` / `.venv` (both git-ignored). A missing or stale install produces misleading
failures (`Cannot find module`, `ModuleNotFoundError`, `TS2307`) that look like broken code. Install them from the
branch's **own lockfiles** — never symlink, never copy the main repo's tree (it can be older than the branch). This is
the ONLY way to install dependencies (`heavy-guard.py` denies direct installs):

```bash
python3 .agents/scripts/workspace-setup-deps.py <CODE>
```

(the ticket's worktrees; idempotent; run it ALONE in its own Bash call.)

- Per worktree: Node projects with their declared manager (`pnpm --frozen-lockfile` when
  `packageManager`/`pnpm-lock.yaml`, else `npm ci`); Python projects with `uv` into their own `.venv`.
- Heavy and **serialized** (the script takes the global lock itself): expect minutes and ~4 GB total.
- **A worktree without deps is not usable** for `/check` / `/plan-run` — do not skip this step.
- **If the install fails**, STOP and report the repo + the error — never hand off a worktree without lockfile-accurate
  dependencies (check the lockfile/manager first, e.g. a pnpm lock older than the declared `packageManager`).

## 6. Report (in the user's language)

- The ticket record created in the DB (`/ticket-view` shows it) — and whether the content came from the ClickUp pull
  (read-only) or from the free-text fallback, and which fields were filled vs. left as placeholders.
- The worktrees created (`.agents/tickets/<CODE>/code/<repo>/`) with their work branch `<type>/<CODE>`, for **the
  chosen repos** (or noted as "already existed").
- Session: to work on it with the automatic ticket context and the path guard, open it with `aix <CODE>` (this
  conversation keeps `<CODE>` as the adopted ticket).
- Prior context from general knowledge (§3a): the sources and lines that mention the ticket, or nothing.
- Reminder: Sprint points / Estimated time are filled later by `/ticket-prepare`; the plan is created later by
  `/plan-analyze`.
- Reminder: the branch is LOCAL only — push it when ready. This skill PULLS from ClickUp (read-only) but NEVER writes
  to it.

# IMPORTANT
- Run inside the workspace root (`.agents/` lives there).
- **CREATE ONLY — never read or modify existing tickets.** Do NOT open `ticket.md`, `plan.md`, comments, or reviews of
  ANY other ticket. The ONLY reads permitted are `.agents/templates/ticket.md` and the existence check. Do NOT infer
  context from selected text or from other tickets — ask the user instead.
- **The code comes from the session (`aix <CODE>`) — never asked.** The only questions left are the free-text content
  (only when the ClickUp pull is unavailable) and the fix/feat type; they use `AskUserQuestion` (plain chat if the form
  cannot render) and the user answers there — NEVER answer yourself.
- **There is NO default content: if the user dismisses or skips a question, STOP and re-ask. Never generate with
  guesses.**
- This skill creates the ticket's record AND the local work branch `<type>/<CODE>` from `origin/dev` **inside the
  per-ticket worktree** `.agents/tickets/<CODE>/code/<repo>/` **for the chosen repos** (§4 form; skipped when only one project is present). The work
  branch is NEVER checked out in the main repo.
- **ALWAYS `git -C <repo> fetch origin` BEFORE creating the worktree** — the branch MUST be based on the freshly
  fetched `origin/dev`, never on a stale ref.
- If the ticket already exists: ABORT (do not overwrite).
- **NEVER push** — the branch is local; `/deploy-iop` and `/deploy-dev` push it, and `/deploy-dev` creates and
  completes the PR to `dev`. `production` is NEVER reached from a ticket — only through a release (`/deploy-prod`).
- Branch naming and flow: see `.agents/rules/git-branches.md`.
- **Anti-Freeze**: run the commands synchronously. No background/polling with waits >10s.
