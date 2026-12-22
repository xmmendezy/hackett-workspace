# CLAUDE.md — AIXelerator workspace

Chat with the user in **the user's language** (English by default, Spanish if they write Spanish); everything generated
(code, commits, PRs, tickets, plans, comments, docs, reviews, anything under `.agents/`) is always **English**.

## 1. Read first (every session)

1. This file.
2. `.agents/docs/design.md` (decisions) and `.agents/docs/claude-environment.md` (verified facts about this environment).
3. ALL files in `.agents/rules/` — always-on standards (code style, lint, quality, execution limits, git branches,
   deployment IOP, RTK, scripts).
4. Skills in `.claude/skills/<name>/SKILL.md` are the workflows (the user types `/<name>`). Read only the one being run.
5. If a ticket is adopted, its documents (see §3).

## 2. Non-negotiables

- **Heavy commands**: builds, test suites, repo-wide typecheck/lint, `pytest`, `docker build` MUST run through
  `python3 .agents/scripts/safe-run.py` from the workspace root, ONE at a time (global lock + thermal guard). The project hook
  `.agents/scripts/heavy-guard.py` (registered in `.claude/settings.json`, with `permissions.deny` as a backstop)
  rewrites a lone heavy command through `safe-run.py` automatically; a heavy command mixed with others (`&&`, `;`, `&`),
  a `safe-run` call next to another heavy command, and project dependency installs (`npm ci/install`, `pnpm`, `uv pip`) are
  DENIED — run them alone, one per Bash call; project installs only via `workspace-setup-deps.py` (global `-g` tool
  installs are allowed). **`safe-run.py` always exits 0**: read its last line `VERDICT=OK EXIT=<n>` (or `LOCK_BUSY` /
  `TEMP_ABORT` / `MEM_ABORT` / `TIMEOUT`); `EXIT≠0` means the command failed; 137/134/139 = killed = stop. Never defeat
  the guard. **Sub-agents can never run heavy commands**: they report the exact command and the orchestrator runs it.
  The same hook compacts output with `rtk` except where content must stay intact (`cat`, `head`, `grep`, `find`,
  `git diff`/`show`, `curl`, `jq`, `vitest related`); `rtk proxy <cmd>` gives raw output, `AIX_RTK=0` disables it.
  TypeScript is checked ONLY with the project's own binary: `node node_modules/typescript/bin/tsc --noEmit` (never `rtk tsc`).
- **Git**: never `add` / `commit` / `reset` / `push` unless the invoked skill authorizes it (see
  `.agents/rules/git-branches.md`). The agent pushes only the work branch `<type>/<CODE>`, the IOP branch
  `iop/<username>`, or the release branch; never `dev` / `production`. No attribution trailer (`Co-Authored-By`,
  "Generated with…") in commits or PRs.
- **PR automation**: `/deploy-dev` creates and **completes** the PR to `dev` via `python3 .agents/scripts/azure-pr.py`
  (`--no-approve --complete --yes`; Azure DevOps rejects self-approval and `dev` has no reviewer policy). The PR to
  `production` (release) stays the user's.
- **App startup**: `/check-full` includes the **app startup smoke** (`app-smoke.py`): build OK ≠ app starts. `SMOKE=FAIL`
  blocks; `SMOKE=EXTERNAL` (infra/env) is reported, not blocked.
- **Pre-existing errors**: ignore only if they do not affect our work or the app startup; otherwise fix them.
- **Identity**: the IOP username and the git `user.name`/`user.email` come ONLY from the IOP MCP `whoami`, saved by
  `workspace.py identity set` in `workspace.local.json`. Git identity is written per repo with `git config --local`
  (`workspace.py identity apply`); never `--global`/`--system`, never the machine's global values, never asked from the user.
- **Secrets**: the Azure DevOps PAT lives ONLY in `~/.config/azure/pat` (mode 600) or `AZURE_DEVOPS_EXT_PAT`; the ClickUp
  token only in `clickup-cli`'s own store. Never print, log, commit or paste them in chat; never write them in `.agents/`.
  Passwords never pass through this conversation.
- **ClickUp**: writes are confirm-gated. `/deploy-dev` chains `ticket-write-comment` (the user approves the text in its publish form), which publishes it, and then sets the status to `deployed to dev`.
- **Worktrees**: ticket code lives in `.agents/tickets/<CODE>/code/<repo>/`; main repos keep only `dev` / `production`.
  Sessions open at the workspace root.
- **No suppressions**: no `as any`, `@ts-ignore`, `# noqa`, `// eslint-disable`.
- **Images**: use only `<basename>.context.md`; never inspect raw images.
- **Artifacts MCP**: never use the `artifacts` MCP. Write plans in the chat or in the ticket documents.
- **The user's interface is skills (`/name`) and the `./aix <CODE>` launcher** — never tell the user to type scripts or CLI
  commands: run them yourself and report. Ask the user only about behaviour/product choices or irreversible actions.
- **Skills**: typing a skill authorizes the side effects it defines; do not add gates a skill does not have. A change to a
  skill's behaviour is proposed to the user before it is applied.

## 3. Tickets (the user works one ticket at a time)

Tickets live in ONE local SQLite DB (`.agents/db/knowledge.db`, git-ignored; `kdb.py` is the plumbing). Documents
(ticket.md, plan.md, plans/…, comments/…, commits.md, commits/…, docs.md, pr/…, reviews/…, summary.local.md) are markdown TEXT
with a revision history: read with `kdb.py get <CODE> <name> [--rev N]`, list with `ls`/`browse`, write with
`put <CODE> <name> --file <temp> --base-rev <N>` (exit 6 = conflict: re-read, merge, retry). ClickUp only through
`kdb.py sync-run <CODE> pull|push|comment|all …`. Images and other binaries stay as files in
`.agents/tickets/<CODE>/assets/` (git-ignored); the DB keeps a reference and the text of their `.context.md`.

- The user opens a session with `./aix <CODE>` (`aix.ps1` on Windows): it resumes the session named `<CODE>` or starts it,
  sets `AIX_TICKET`, and never passes `--model`. The `SessionStart` hook (`claude-session-start.py`) injects
  `Adopted ticket: <CODE>` with the ticket's paths; state it in your first reply and read the ticket, its plan,
  `commits.md` and the latest comment from the DB. `python3 .agents/scripts/ticket-session.py get` returns the code.
- When the user says "Trabajemos en el ticket <CODE>" and `.agents/tickets/<CODE>/` does not exist, run `/ticket-create`.
- `ticket-path-guard.py` denies Edit/Write on another ticket's folder and on the main repo checkouts: ticket code is
  edited ONLY in `.agents/tickets/<CODE>/code/<repo>/`. It is a safety net for the edit tools, not a sandbox.
- A session started without `aix`/`-n <CODE>` has no ticket and no guard; if the user adopts one mid-session, keep it in
  the conversation and prefix `AIX_TICKET=<CODE>` on `ticket-session.py get`. Prefer telling them to restart with `aix <CODE>`.
- Browsing: `/ticket-view`, `/ticket-comments`, `/ticket-plans`, `/ticket-commits`, `/ticket-docs`, `/ticket-prs`,
  `/ticket-reviews`, `/ticket-attachments` (`--list`, `--last`, `--all`, `--count`, `<#|date|name>`); `/ticket-search` looks
  across ALL tickets — use it BEFORE rewriting code another ticket touched. `/db-health` checks the DB.
- **Closed tickets**: `./aix <CODE>` / `/ticket-create` on a closed ticket offers to RECOVER it (`kdb.py reopen`), never to create it.
  The DB alone decides whether a ticket exists/is open/closed; folders hold only worktrees and asset files.
- **Fake tickets** (`./aix <CODE> --fake`): local-only tickets for work with no ClickUp task. The code must not be a real
  ticket (DB or ClickUp: `kdb.py fake-check`). The DB flag makes `sync-run` refuse (exit 5); NEVER read or write ClickUp for
  them (no sync, comments, statuses, points/estimate), even if asked. `kdb.py state <CODE>` prints `fake`. They are not
  exported by `/db-export` unless `--include-fake`.
- **General knowledge**: `/knowledge-add` stores calls (Teams .vtt/.docx/pasted), PDFs, documents and notes as `KN-<hash>` records (type
  `knowledge`: `source.md` raw + `digest.md` English, EVERY mentioned ticket kept); `/knowledge-view` browses; `kdb.py mentions <CODE>`
  feeds `ticket-create`, `plan-analyze` and `ticket-view`. Never listed as tickets; never written to ClickUp or a ticket document.
- **Transfer**: `/db-export [CODE …] [--include-knowledge|--knowledge-only] [--no-raw]` (no codes = all tickets) writes a ZIP to the git-ignored `.agents/transfer/`; `/db-import` MERGES it.
- Safety: never copy or edit the DB file by hand and never put it on a network/synced folder; if a session warns about the
  DB, do not write and offer `/db-health`.

## 4. Workspace and projects

Projects are an open list in `workspace.json`; skills read it through `python3 .agents/scripts/workspace.py`
(`list [--present]`, `doctor`, `register`, `note`/`notes`). `/workspace-setup` installs what the machine needs,
`/workspace-add-project` clones projects, `/workspace-doctor` checks and repairs. `workspace.local.json` (git-ignored) is
per-machine memory: which projects are added, the doctor result and discoveries. Project lists in skills show only
present projects ("All" first); with a single present project there is no form. Details: `.agents/docs/design.md`.

## 5. Skills

**Overview document**: `workspace-overview.docx` (workspace root, tracked, English) explains the whole workspace to the team.
It is generated from `.agents/docs/workspace-overview.md`: when you add or change a skill, script, rule, hook or flow, update that source
(matching section and the counts in its §1) and rebuild with `python3 .agents/scripts/build-overview-docx.py` (needs `python-docx`) in the same change.

Skill names are namespaced by area: `ticket-*` (read: `view|comments|plans|commits|docs|prs|reviews|attachments|search`;
lifecycle: `create|add-project|prepare|sync|scan|close`; writing: `write-comment|write-docs|analyze-image`),
`plan-analyze|run|review`, `check`, `check-full`, `git-commit|sync-from-dev|sync-repos|cleanup`,
`deploy-iop|deploy-iop-status|deploy-iop-sync-from-dev|deploy-dev|deploy-prod`, `workspace-setup|add-project|doctor`,
`knowledge-add|view`, `db-health`, `db-export`, `db-import`, `usage-report`. Conventions: models by **full ID only**; `disable-model-invocation: true` for skills with side
effects; resolve the ticket with `` !`python3 .agents/scripts/ticket-session.py get` `` style injection. Template:
`.agents/templates/claude-skill.md`; fidelity review of a changed skill: `.agents/tests/fidelity-audit.md`.


**Chained skills.** When a skill says CHAIN / "follow `.claude/skills/<name>/SKILL.md`" (e.g. `deploy-iop`, `deploy-dev`,
`deploy-prod` and `ticket-prepare` end with `ticket-write-comment`), `Read` that file and execute its steps inline in the
same turn. Do NOT use the `Skill` tool for it (a skill with `disable-model-invocation: true` cannot be started that way)
and never stop saying the user must type it: typing the parent skill authorizes the whole chain. The chained skill keeps
its own confirm gates (e.g. the ClickUp post), and a chain is only skipped when the parent says so (e.g. `plan-only`).

## 6. Models and cost

- Default model **Claude Sonnet 5.5** (org-managed; a project `model` setting is ignored). Allowed (org allowlist):
  `claude-sonnet-5-5`, `claude-opus-5-5`, `claude-sonnet-5`, `claude-haiku-4-5`. Haiku 5.5 and Fable are NOT available.
- A skill's `model:` applies only to the turn that invokes it (the user types `/<name>`); the CLI `--model` overrides it. A
  model switch costs a prompt-cache miss: for long contexts prefer `context: fork` for skills that need Opus.
- Sonnet 5.5 day to day; Opus 5.5 for plan analysis / review / hard debugging; Haiku 4.5 only for mechanical sub-agents.
- Sub-agents (`.claude/agents/`): `explorer` (Haiku 4.5, read-only: big reads, "where is X defined/used", ticket
  history), `reviewer` (Opus 5.5, read-only, only when the user asks), `implementer` (Sonnet 5.5, edits one unit of a plan
  in the ticket worktree). Delegate large reads to `explorer`.
- Code search: the `codegraph` MCP (TypeScript/TSX only) answers symbol / caller / dependency questions; Grep for Python
  and non-code files.
- **Cost**: keep conversations short — `/clear` between unrelated tasks, finish a long task and reopen the ticket with
  `aix` (the state lives in the DB). Project settings apply `autoCompactWindow: 200000` and `promptCacheTtl: "1h"`; `aix`
  starts a FRESH session when the previous one holds > 150k tokens (`aix <CODE> --old` forces the resume).
  `/usage-report` shows the spend (`.agents/docs/claude-usage-report.md`); the organization's `/usage` is the authority.
- The company allows only Claude: do not set up or suggest another tool/provider as a fallback.

## Project

Sales-intelligence / research (XT) platform made of **independent git repositories** (the projects of `workspace.json`; today `web-ui`, `app-api`, `aix-ai-api`).
The workspace root is its own git repo that only holds the tooling; the projects are cloned inside it and ignored by it:

| Repo | Stack | Purpose |
|------|-------|-----------|
| `app-api/` | NestJS 11 + Express 5 + MongoDB (Mongoose 8) + Clerk JWT + Swagger (`/api`) | Backend: feature modules (controller → service → DTO → schema), multi-tenant auth by `org_slug`, RBAC |
| `web-ui/` | Next.js 16 + React 19 + RTK Query + Tailwind | Frontend: pages under `app/(v3)/`, components in `components/aix-v3/`, RTK state in `redux/services/` |
| `aix-ai-api/` | Python 3.12 + FastAPI (uvicorn) + Pydantic + AWS S3/OpenAI + Postgres/DocumentDB + alembic | Backend microservice "OneStream Xelerator Backend API": layered `routers → services → modules → global_utils`; OneStream analysis (HOPE), XML processing, PDF reports, MCP servers |

- Ticket branches `<type>/<CODE>` are independent per repo; the sync flow lives in `.agents/rules/git-branches.md`.
- `app-api/CLAUDE.md` is the authoritative reference for `app-api/` (architecture, NestJS
  patterns). For `aix-ai-api/`, read its own `.claude/rules/` (git-workflow, security,
  testing, performance, ...) and `.cursor/skills/`.

## Quick Commands

### web-ui (`cd web-ui`)

```bash
npm run dev            # Next.js dev server
node node_modules/typescript/bin/tsc --noEmit   # Typecheck (strict), the project's own TypeScript. No npm script exists.
npm run lint           # next lint
npm run test           # vitest run (pure helpers/logic only — see below)
npm run build          # next build
```

> ⚠️ **Current `tsc --noEmit` state**: the repo has PRE-EXISTING type errors in unrelated
> legacy files (`src/repositories/json/*`, `src/services/*`, `utils/mermaid*`,
> `utils/ai-insights.ts`, etc.). Before declaring a change complete: verify that **your
> modified files** report zero errors. Fixing the pre-existing ones is not required in the
> same PR.

### app-api (`cd app-api`)

```bash
npm run start:dev      # NestJS dev server with hot reload (port 3000)
npm run build          # nest build
npm run lint           # eslint (uses --fix; review the diff before committing)
npm test               # jest (specs next to the source, *.spec.ts)
```

### aix-ai-api (`cd aix-ai-api`)

```bash
uvicorn main:api --reload --host 0.0.0.0 --port 8000   # FastAPI dev server
python -c "from main import api; print('All dependencies OK!')"   # deps/build smoke
python -m ruff check app/ tests/ scripts/               # lint gate (ruff)
pytest tests/path/to/test_x.py                          # tests (SCOPED only — never the full suite)
python -m alembic upgrade head                          # DB migrations
```

> ⚠️ Python/FastAPI: strict layering (`routers → services → modules → global_utils`), Pydantic
> models for I/O, ruff is the lint gate; mypy is a tracked follow-up (not configured yet). NEVER
> run the full `pytest` suite — scope it to the changed tests. See
> `.agents/rules/code-style-guide.md` (Python section).

## Key structure

| Path | Purpose |
|------|-----------|
| `web-ui/app/(v3)/companies/[companyId]/sales-intelligence/page.tsx` | Sales-intelligence page |
| `web-ui/components/aix-v3/` | v3 components (modals, tables, workspaces) |
| `web-ui/redux/services/opportunityApi.ts` | RTK API for opportunities (tags `LIST`/`SEARCH`/`{id}`) |
| `web-ui/lib/rbac/permission-catalog.ts` | RBAC permission catalog (single source of truth) |
| `web-ui/hooks/usePermissionCheck.ts` | Permission check hook |
| `app-api/src/opportunities/` | Opportunities module (controller/service/dto) |
| `app-api/src/data/` | Repository-like layer over Mongoose (Data pattern) |
| `app-api/src/guards/permission.guard.ts` | Backend RBAC guard |
| `aix-ai-api/app/routers/` | FastAPI routers (thin HTTP layer) |
| `aix-ai-api/app/services/` | Business-logic services |
| `aix-ai-api/app/modules/` | Domain modules (`application_analysis`, `xml_destroyer`, `pdf_generator`) |
| `aix-ai-api/app/global_utils/` | Infrastructure (S3, config) |

## Important conventions

- 🚩 **Heavy commands go through the wrapper**: every test/build/repo-wide typecheck runs via
  `python3 .agents/scripts/safe-run.py` (global lock + thermal guards). The `heavy-guard.py` hook rewrites unwrapped
  heavy commands and `permissions.deny` denies them as a backstop — never run them concurrently, not across
  sub-agents nor across repos. See `.agents/rules/execution-limits.md`.
- **Ticket code = worktrees**: each ticket works in a git worktree per chosen repo at
  `.agents/tickets/<CODE>/code/<repo>/`; the main repos keep only `dev`/`production`. One session = one ticket. Each
  worktree gets **real** dependencies installed from its own lockfiles (`workspace-setup-deps.py`, run by `ticket-create`
  and `ticket-add-project`; `check` re-syncs) — never symlinks, never `cp -al`, and never call the repo broken before
  syncing. See `.agents/rules/git-branches.md`.
- **Ticket sync = `/ticket-sync`** (ClickUp through `kdb.py sync-run`): ClickUp is the source of truth for `## Summary`
  and `## Fields`. `pull` is read-only (default); `push`/`comment` are confirm-gated (never silent). Local-only
  documents are PROTECTED (`## Work log`, `## Commit context`, `commits.md`, `commits/`, `plans/`, `docs.md`,
  `summary.local.md`).
- **Deployment model**: **IOP = test** (a cloud-grade sandbox, driven through the **IOP MCP**),
  **`dev` = the ticket's final step** (the PR target), **`production` = releases only** — we promote
  `dev` → `production` through a **release branch** (`release/<YYYY-MM-DD>`, `/deploy-prod`),
  never per ticket and never by direct push. No `-dev` branches, no cherry-picking. IOP URLs are
  **global per user** (`.agents/iop/env.json`). See `.agents/rules/deployment-iop.md` and
  `.agents/docs/iop.md`.
- **IOP check**: before the first IOP network op, confirm IOP answers with `whoami` of the `iop` MCP; if it does not → STOP.
- **Strict TypeScript** (`strict: true` in `web-ui/tsconfig.json`). **Forbidden**: `as any`,
  `@ts-ignore`, `@ts-expect-error`, `// eslint-disable`, `// biome-ignore`.
- **Python (`aix-ai-api`)**: no `# noqa` / `# type: ignore` suppressions; no new
  `per-file-ignores` in `pyproject.toml`; ruff is the lint gate; strict layering; Pydantic for
  I/O. Scope pytest to the changed tests.
- **RTK Query**: every mutation that affects lists must declare correct `invalidatesTags`;
  do not call `refetch()` manually when tag invalidation already covers it.
- **RBAC**: new UI actions are gated with `usePermissionCheck("<permission>")`; every new
  permission is added first to `web-ui/lib/rbac/permission-catalog.ts`.
- **Modal pattern**: v3 modals use z-`[60]` and internal views (create/rename/select);
  do NOT nest shadcn `Dialog` (z-50) inside them — it gets covered.
- **Styles**: Tailwind, utility classes; brand color prefix `#245CE8`.
- **Commits**: Conventional Commits (`type(scope): subject`), see `/git-commit`.
  **Scopes and content ALWAYS in English** (never Spanish): valid scopes in
  `.agents/rules/quality-standards.md`. This applies to commits, PRs, and any output generated
  under `.agents/`.
- **No CI**: no GitHub Actions; quality is validated locally with `/check` (fast, iterative) and `/check-full` (pre-close
  gate: `next build` for web-ui; ruff + scoped pytest + startup smoke for aix-ai-api).
- **Workspace repo**: `.agents/`, `.claude/`, `CLAUDE.md`, `README.md`, `aix`, `aix.ps1` and `workspace.json` live in the
  workspace-root git repo — versioned for history/handover and NEVER part of the code repos. Bootstrap a fresh machine by
  cloning it, opening `claude` at the root and running `/workspace-setup`, then `/workspace-add-project`. Any output that
  goes INTO a code repo (commit message, PR content) or ClickUp MUST be self-contained: **never reference local paths**
  (`.agents/...`, `/home/...`); use branches, commit hashes, PR URLs, or ticket links instead.

## Path Aliases

| Repo | Alias | Resolves to |
|------|-------|------------|
| web-ui | `@/*` | `web-ui/` (repo root) |
| app-api | `src/*` (in jest) / `tsconfig-paths` | root `app-api/src` |
| aix-ai-api | imports rooted at `app/` (pytest `pythonpath=app`) | `aix-ai-api/app` |

