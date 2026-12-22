# AIXelerator — Workspace Guide

How the **agent workspace** works: `CLAUDE.md`, `.claude/` and `.agents/`. It documents the tooling around the code
projects, not the product code of the projects themselves.

The workspace root is its own git repo that only holds the tooling. The code projects (listed in `workspace.json`;
today `web-ui`, `app-api`, `aix-ai-api`) are independent git repositories cloned inside it and ignored by it.

> Verified on Linux. macOS and Windows have not been tested yet: skills record what they discover on each machine
> (`python3 .agents/scripts/workspace.py notes`) so the maintainer can fix the repo for everyone.

---

## 1. First run on a machine

1. Clone this repo and open `claude` in its folder (or run `./aix` — `aix.ps1` on Windows — which checks for Python 3.9+
   first and tells you what to do if it is missing).
2. `/workspace-setup` — installs the tools the machine needs (Python, Node, clickup-cli, rtk, …) and checks credentials.
3. `/workspace-add-project` — pick the projects you will work on (one, several or **All**); each is cloned, its `dev` /
   `production` branches are prepared and its dependencies are installed.
4. `/workspace-doctor` — at any time, checks the machine and offers to repair what is broken.

Credentials: the Azure DevOps PAT lives only in `~/.config/azure/pat` (mode 600); the ClickUp token only in
`clickup-cli`'s own store. They are never typed in the chat.

## 2. Daily use

```
./aix <CODE>        # open (or resume) the session of one ticket
/ticket-create      # first time: creates the ticket's record and worktrees
/ticket-prepare     # points, estimate, plan outline
/plan-analyze       # analyse / write plan.md
/plan-run           # implement the plan (sub-agents edit, the orchestrator verifies)
/check, /check-full # quality gates (fast / pre-close)
/git-commit         # commit messages for the ticket's changes
/deploy-iop         # test in the per-user IOP sandbox
/deploy-dev         # PR to dev + ClickUp status
/ticket-close
```

The user's interface is the skills (`/name`) and the `aix` launcher; scripts are plumbing the agent runs itself.
One session = one ticket. Ticket code lives in worktrees at `.agents/tickets/<CODE>/code/<repo>/`; the main
checkouts keep only `dev` / `production`.

## 3. Layout

| Path | What |
|---|---|
| `CLAUDE.md` | Entry point: non-negotiables, tickets, workspace, models. Read first. |
| `.claude/skills/` | The skills (workflows the user types as `/name`), including `/knowledge-add` and `/knowledge-view` (calls, PDFs and notes as searchable general knowledge). |
| `.claude/agents/` | Sub-agents: `explorer`, `reviewer`, `implementer`. |
| `.claude/settings.json` | Hooks (heavy-command guard, ticket path guard, session start) and permissions. |
| `.agents/rules/` | Always-on standards: style, lint, quality, execution limits, git branches, IOP deployment, RTK. |
| `.agents/docs/` | `design.md` (decisions), `claude-environment.md` (verified facts), `iop.md`, `claude-usage-report.md`. |
| `.agents/scripts/` | Plumbing in Python (cross-platform): `kdb.py`, `safe-run.py`, `workspace.py`, `workspace-setup-deps.py`, … |
| `.agents/templates/` | Ticket, plan and PR templates; the skill template. |
| `.agents/tests/` | Tests of the plumbing and the skill fidelity-audit brief. |
| `.agents/tickets/` | Local ticket assets (images…). **Git-ignored.** Ticket text lives in the knowledge DB. |
| `.agents/db/` | The local SQLite knowledge DB (tickets, documents with revisions). **Git-ignored.** |
| `.agents/backups/` | Automatic backups of the knowledge DB (14 kept). **Git-ignored.** |
| `.agents/transfer/` | ZIPs made by `/db-export` (tickets and general knowledge). **Git-ignored.** |
| `.agents/iop/env.json` | Per-user IOP environment state. **Git-ignored**; `/deploy-iop` regenerates it from the IOP MCP. |
| `workspace.json` | Tracked list of the projects that CAN be added (name, path, remote, branch, requirements). |
| `workspace.local.json` | Git-ignored per-machine memory: added projects, doctor result, discoveries. |

## 4. Heavy commands

Builds, test suites, repo-wide typecheck/lint and `docker build` run through `python3 .agents/scripts/safe-run.py`,
one at a time (global lock, thermal and memory guards). The `heavy-guard.py` hook rewrites a lone heavy command
automatically and denies mixed ones. Read the last line `VERDICT=OK EXIT=<n>`: `EXIT≠0` is a failure.
See `.agents/rules/execution-limits.md`.

## 5. Git model

- Work branch `<type>/<CODE>` per repo, created from `origin/dev` in the ticket worktree.
- `iop/<username>` is the per-user test branch (IOP = test); `dev` is the ticket's final step (PR target);
  `production` is only for releases through `release/<date>` (`/deploy-prod`).
- The agent commits or pushes only when the invoked skill authorizes it. No attribution trailers.
  Details: `.agents/rules/git-branches.md`.

## 6. Models and cost

Sonnet 5.5 day to day; Opus 5.5 for plan analysis, review and hard debugging; Haiku 4.5 for mechanical sub-agents.
Keep conversations short; `/usage-report` shows the spend. See `CLAUDE.md` §6.

## 7. Maintaining the workspace

- A new skill starts from `.agents/templates/claude-skill.md`; a change to a skill's behaviour is proposed first and
  reviewed with `.agents/tests/fidelity-audit.md`.
- Decisions live in `.agents/docs/design.md`; facts verified about the environment in `.agents/docs/claude-environment.md`.
- Commit messages and PRs are Conventional Commits in English, with the scopes of `.agents/rules/quality-standards.md`.
