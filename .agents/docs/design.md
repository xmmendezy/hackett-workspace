# Workspace design and decisions

Current decisions behind the skills, scripts and hooks. When a decision changes, edit the entry in place.

## Workspace and projects
- **Projects are an open list** in `workspace.json` (`name`, `path`, `remote`, `branch`, optional `requires`). Nothing in
  the skills, rules or scripts assumes a fixed set; skills read the list through `python3 .agents/scripts/workspace.py`.
- **Present projects** = folder exists and is a git repo. `workspace.local.json` (git-ignored, per machine) is memory
  only: added projects, tool versions, last doctor result, ClickUp-auth cache (24 h, per OS) and **discoveries**
  (`workspace.py note|notes`: right binary, package manager, routes that worked, errors). The filesystem always decides.
  States: present / unregistered (hand clone, counts as present) / missing (recorded, folder gone) / available.
- `workspace.py register` hides a project folder with `.git/info/exclude`; the tracked `.gitignore` is never edited.
- **Forms**: a project list always shows ONLY present projects ("All" first, multi-select), except
  `workspace-add-project`, which lists the ones not cloned yet. With a single present project there is no form.
  `ticket-create` creates worktrees for the chosen repos; `ticket-add-project` adds one later; `deploy-prod` asks which
  repos go in the release; `git-sync-repos` and `git-cleanup` ask "all or specific".
- **Ticket skills** (`deploy-dev`, `plan-run`, `check`, …) work on the repos the ticket has as worktrees.
- **`deploy-iop`** deploys the UNION: every present project that has its `iop/<username>` branch, regardless of the
  ticket. The ticket's own repos only decide what gets merged in this run; everything else of the catalog stays on `dev`.
  `merge-only` does everything except the real deploy (merges, pushes, gates, ClickUp comment and status), so several
  tickets can be merged first and the last one deploys.
- **`workspace-setup`** installs what the WORKSPACE needs (no selection form), never shares passwords (native system
  dialogs or the user's terminal) and ends with the `workspace-add-project` flow, which installs each cloned project's
  packages through `workspace-setup-deps.py --workspace <name>`.
- **Python first, two phases**: phase 1 is the agent itself (no script) finding or installing Python and saving the
  command that worked (`python3` / `python` / `py -3`); phase 2 uses `workspace.py doctor`. The `aix` launchers check for
  Python 3.9+ before opening Claude.
- **Discoveries, not skill edits**: on a new OS the skills record what they learn in `workspace.local.json`; the user hands
  it to the maintainer, who updates the repo; other machines pull.
- **Doctor contract**: `workspace.py doctor` lets other skills skip READINESS checks only. A confirmation that protects an
  action (push, delete, deploy, force-push, ClickUp write) is never skipped.

## Identity

- Who the developer is (IOP username, git name, git email) has ONE source: the IOP MCP `whoami`. It is saved in the
  git-ignored `workspace.local.json` (`workspace.py identity set|get`); `.agents/iop/env.json` and every `iop/<username>`
  branch derive from it.
- The git identity is configured per repository with `git config --local` (`workspace.py identity apply`), run by
  `/workspace-add-project`, repaired by `/workspace-doctor` and re-checked by `/git-commit` before every commit. Ticket
  worktrees share their repo's local config. Global/system git config is never read or written.

## Tickets
- One local SQLite DB (`.agents/db/knowledge.db`, git-ignored, `kdb.py`) holds every ticket document with a revision
  history; the DB is the only store of text. Adoption of an older markdown ticket is lazy and automatic, verified byte by
  byte, with a backup first. Images and other binaries stay as files in `.agents/tickets/<CODE>/assets/` (git-ignored):
  the DB keeps a reference and the text of their `.context.md`.
- Writes use optimistic concurrency (`put --base-rev N`; exit 6 = conflict). ClickUp is reached only through
  `kdb.py sync-run`. Releases are pseudo-tickets `REL-<YYYYMMDD>` created and closed at once.
- One Claude session per ticket (`./aix <CODE>`); binding by `AIX_TICKET` and a state file for the path guard.
- `ticket-create` never asks for the code and always takes the content from ClickUp (a failed pull stops the skill).
- `plan-only` means "no code changes in worktrees"; DB bookkeeping (`kdb.py ensure`) is allowed.

- General knowledge: records `KN-<first 8 hex of the sha256 of the text>` (type `knowledge`, dedup by content) holding
  `source.md` (raw, with kind/date/origin header) and `digest.md` (English, written by the agent; lists EVERY ticket code
  mentioned). Same tables and FTS index as tickets, never listed as tickets, no ClickUp. `kdb.py mentions <CODE>` greps the
  digests (a HINT only: the agent finds a ticket's context by reading `knowledge-index` + digests and judging by meaning, per the
  `--ticket` procedure of `knowledge-view`, not by a script; sections that name the code or share the ticket's title/summary words (no embeddings;
  the semantic matching is done by the agent at digest time against `kdb.py catalog`, with a confidence per link, and a
  verified late link is stored with `knowledge-link`). Digest format is topic-based (`### topic` + `Ticket:` lines). "Mine" = IOP `whoami` + the `transcript_alias` note.
  Export/import carry them with `--include-knowledge|--knowledge-only|--no-raw` (merge by revision chain, type must match).
  Decision: no vector DB now (FTS + trigram is enough at this size, no embedding provider is allowed beyond Claude);
  chunking for embeddings is deferred.
- Releases: the documents of a release (`ticket.md`, `comment.md`, `pr/<repo>.md`) live in the DB as the record
  `REL-<YYYYMMDD>` (closed when created). `.agents/releases/<date>/code/<repo>/` holds only the release worktrees and is
  git-ignored.

## Skills behaviour
- Typing a skill authorizes the side effects it defines; do not add confirmation gates a skill's design does not have.
  Behaviour changes to a skill are proposed to the user before they are applied.
- Text to approve (commit messages, ClickUp comments) is shown in full in the chat AND inside the `AskUserQuestion`
  `question` field; never in a `preview` (it gets truncated).
- No attribution trailer (`Co-Authored-By`, "Generated with…") in commits or PRs.
- Language: chat and forms follow the user's language (English by default); everything generated is English. The ClickUp
  comment date line stays in Spanish (an artifact format).
- Models are named by full ID. Opus 5.5 for plan analysis / run / review; Sonnet 5.5 otherwise; Haiku 4.5 only for
  mechanical read-only sub-agents. Never use the `artifacts` MCP.
- Typecheck always uses the project's own TypeScript: `node node_modules/typescript/bin/tsc --noEmit` through
  `safe-run.py --cwd <worktree>`. `rtk tsc` (global/newer TypeScript, false `TS5108`) is vetoed and denied by the hook.

## Heavy commands and safety
- Builds, tests, repo-wide checks and installs go through `safe-run.py` (global lock, thermal and memory guard, CPU cap on
  Linux, process-tree reaping on every exit path). Its last line is `VERDICT=OK EXIT=<n>`; `EXIT=134/137/139` = killed =
  failure: stop. The `heavy-guard.py` hook rewrites a lone heavy command, denies mixed ones and project dependency
  installs (global `-g` installs pass), and blocks sub-agents from heavy commands. Project installs only through
  `workspace-setup-deps.py`.
- All scripts are Python (stdlib only); `aix` and `aix.ps1` are the only launchers. Verified on Linux only.
- Credentials are only checked, never created or printed: ClickUp login (`clickup-cli setup`, in the user's terminal) and the
  Azure PAT (`~/.config/azure/pat`, mode 600). Git uses a host-scoped credential helper that reads the PAT file.
- DB safety: WAL + `synchronous=FULL`, one writer at a time, append-only revisions, integrity check at session start,
  daily backups (14 kept; refused when the DB is damaged) plus one before each create/close/reopen/import. Backups live in `.agents/backups/` (git-ignored, inside the workspace so nothing is left behind elsewhere). The DB lives on a local disk.
- Cost: keep conversations short; `autoCompactWindow: 200000`, `promptCacheTtl: "1h"`; `aix` starts a fresh session when
  the previous one holds more than 150k tokens. Claude only: no fallback to another provider.
