---
trigger: always_on
---

# Quality Standards & Commit Rules — web-ui + app-api (TypeScript) + aix-ai-api (Python)

## 🚩 PROHIBITED OPERATIONS (Anti-Freeze)

1. NEVER use unbounded wait times in async command polling (>10s).
2. NEVER run `git add`, `git commit`, `git reset`, `git checkout` (to discard), `git push`,
   or `git pull` — reserved for the user, EXCEPT inside the explicit git skills, which authorize
   the agent when the user invokes them (see `.agents/rules/git-branches.md`): `/ticket-create`,
   `/ticket-close`, `/git-commit` (generates the messages, then — only on the user's form choice —
   `add` + `commit` + optional `push` of the worktree), `/git-sync-from-dev`,
   `/deploy-dev`, `/deploy-iop`, `/deploy-iop-sync-from-dev`, `/deploy-prod`,
   `/git-sync-repos`, `/git-cleanup`. The agent **pushes ONLY the work branch
   `<type>/<CODE>`, the IOP branch `iop/<username>`, and the release branch `release/<YYYY-MM-DD>`
   with its checkpoint tag `prod-checkpoint/<YYYY-MM-DD>`** (`/git-commit` option 3, `/deploy-dev`,
   `/deploy-iop`, `/deploy-iop-sync-from-dev` with `--force-with-lease`, and `/deploy-prod`);
   **the ticket PR to `dev` MAY be created, approved and completed by `/deploy-dev`** via
   `.agents/scripts/azure-pr.py` (confirm-gated `--yes`). The PR to `production` (release)
   **ALWAYS stays with the user**. The agent NEVER pushes `dev` or `production`.
3. If a skill requires staged changes and none are found, STOP and ask the user to stage
   them manually.
4. NEVER run heavy commands (test suites, builds, repo-wide typecheck/lint) **concurrently** —
   not across sub-agents/tasks and not across the repos (web-ui, app-api, aix-ai-api).
   Run them one at a time, synchronously, on the orchestrator (see
   `.agents/rules/execution-limits.md`).
5. NEVER emit **no-op or duplicate tool calls** — `true`, `:`, `echo ok`, or repeating a command
   that yields no new information. They cannot change a decision and they burn the turn. **Two in a
   row → STOP and report**; they count as failures for the "3 consecutive failures → stop" rule.
   A skill's **STOP** means stop: never "probe" to double-check.

## TypeScript Standards (Strict)

- **No `as any` / `@ts-ignore` / `@ts-expect-error`**: fix, don't silence. Zero tolerance.
- **No debug `console.log`** in committed code. `console.error` is allowed in error handlers.
- **RTK Query**: correct `invalidatesTags` on mutations; no manual `refetch()` when tag
  invalidation already covers it (reference: `web-ui/redux/services/opportunityApi.ts`).
- **RBAC**: every new action gated by a permission from the catalog (`lib/rbac/permission-catalog.ts`).
- **~250 LOC limit** per component/function; refactor if exceeded.
- **No new dependencies without justification**: prefer libraries already present.
- **app-api `npm run lint` is DESTRUCTIVE** (eslint `--fix` repo-wide strips pre-existing type
  assertions and reformats ~200 unrelated files): never run it repo-wide; use scoped eslint on
  the files changed by the current task (see `/check`).

## Python Standards (Strict) — aix-ai-api

- **No `# noqa` / `# type: ignore` suppressions**: fix the root cause, don't silence.
- **No NEW `per-file-ignores` entries** in `pyproject.toml` — fix the code instead.
- **Ruff is the lint gate** (`python -m ruff check app/ tests/ scripts/`); mypy is a tracked
  follow-up (not configured yet).
- **Strict layering**: `routers → services → modules → global_utils` (routers thin; no business
  logic in routers; no HTTP in services).
- **Pydantic models** for all request/response I/O.
- **Pytest scoped** to the changed tests only — never the full suite.
- **~250 LOC guideline** per module/file.

## Pre-Commit Quality Check

Before generating a commit message:
1. Determine the repo(s) with changes (web-ui, app-api, and/or aix-ai-api).
2. Run `/check` INSIDE each repo with changes (serialized — one at a time).
3. Everything must pass. If not, fix and re-run (max 3 attempts).
4. Only then propose the commit message (if the user asked).

## Commit Message Standards

Only generate a commit message if the user EXPLICITLY asks for it.

### Format
- **Header**: `type(scope): subject` (lowercase, no period, max 100 chars)
- **Type**: `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`, `chore`, `revert`
- **Scope web-ui**: `opportunities`, `sales-intelligence`, `landing`, `rbac`, `redux`, `ui`, `hooks`, `xt`, `mcp`, `canvas`
- **Scope app-api**: `opportunities`, `rbac`, `companies`, `tenants`, `discovery`, `auth`, `scripts`, `mcp`, `salesforce`, `assets`
- **Scope aix-ai-api**: `api`, `analysis`, `xml`, `pdf`, `mcp`, `agents`, `db`, `auth`, `scripts`, `observability`
- **Body**: bullet points (`- `) describing what changed and why.

## Language

- **Chat with the user: the user's language.** English by default; if the user writes Spanish, reply in Spanish
  (follow the language they use; never make them ask for it). This applies ONLY to the chat and to the
  questions/forms/reports shown to the user.
- **Generated artifacts: ALWAYS in English** (never Spanish) — code, commit messages, PRs, tickets,
  plans, comments, docs, reviews, and any output under `.agents/`. (The skill "🌐 LANGUAGE"
  notes refer to these ARTIFACTS, not to the chat.)

## Agent workspace repo

- `.agents/`, `.claude/`, `CLAUDE.md`, `README.md`, `aix`, `aix.ps1` and `workspace.json` live in the workspace-root git
  repo — they are NEVER committed into the code repos. Bootstrap a fresh machine by cloning it and running
  `/workspace-setup` then `/workspace-add-project`.
- **Git exceptions**: `/workspace-add-project` (clone/fetch the code repos) MAY run git when the user invokes it. The
  workspace repo itself is committed by the user; the code repos with `/git-commit` (message generation + the chosen
  commit/push option).
- **Workspace-repo commit scopes**: `agents`, `rules`, `skills`, `templates`, `scripts`, `docs`, `config`.
- **Any output that goes INTO a code repo** (commit message, PR content) **or ClickUp** (comment,
  review report posted elsewhere) **MUST be self-contained**: never reference local paths
  (`.agents/...`, `/home/...`). Use branches, commit hashes, PR URLs, or ticket links instead.

## ClickUp links

- ALWAYS use the **FULL** ClickUp ticket URL: **`https://app.clickup.com/t/9015896416/<CODE>`**
  (the team id `9015896416` is required). **NEVER** the short `/t/<CODE>` form.
- If a short link is provided, **normalize it** to the full form before saving it in a ticket, a PR
  (`Related Issue(s)`) or a comment.

## ClickUp comments — ALWAYS show for iteration before publishing

- **Every** comment that will be posted to ClickUp MUST be shown to the user and iterated until
  approved — **even when the `/ticket-write-comment` skill is NOT being run directly** (for example a
  direct `ticket-sync.py comment`, an ad-hoc reply, or a note accompanying an attachment).
  Skipping this is a process violation.
- Mirror `/ticket-write-comment`'s validation loop exactly:
  1. Generate the comment in **English** and save it under the ticket's `comments/` folder
     (`<YYYY-MM-DD>[-n].md`; never overwrite an existing comment file).
  2. Show the **exact English text** to the user (verbatim, **never translated**) via the
     `question` tool with two options: **Publicar comentario** / **Modificar** (free text).
  3. On "Modificar": apply the requested changes, **overwrite the SAME comment file**, and show the
     form again. Repeat until the user approves.
  4. Publish ONLY after the user chooses "Publicar comentario". `ticket-sync.py comment` still
     requires `--yes`, and `--yes` is passed only after that explicit approval.
  5. If the user dismisses or skips the form: keep the comment **local only**; never publish.
- **NEVER** publish a comment on your own initiative, and never read silence as approval.
- ClickUp **attachments** (e.g. `clickup-cli attachment upload`) follow the same rule: obtain the
  user's explicit approval before writing to the ticket.
