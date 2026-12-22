# AIXelerator Workspace — Overview

*Working with an AI agent that knows our process.*

How this repository works, how it helps development, and what tools it includes. Written for the development team.

> **Living document.** Keep it in step with the repository: when a skill, script, rule or flow is added or changed, update the
> matching section and the counts in §1 (last review: 2026-12-22). This Word file is generated from a markdown source; edit the source and rebuild it. `README.md` is the day-to-day usage guide; `CLAUDE.md` holds
> the non-negotiable rules the agent reads; this file explains the whole picture.
>
> **Verified status:** Linux. macOS and Windows are pending testing (see §10).

## Contents

1. [Executive summary](#1-executive-summary)
2. [Where the time goes on a ticket](#2-where-the-time-goes-on-a-ticket)
3. [The core idea: AI with process](#3-the-core-idea-ai-with-process)
4. [The life of a ticket, step by step](#4-the-life-of-a-ticket-step-by-step)
5. [Tool catalog](#5-tool-catalog)
6. [Personal memory: the knowledge base](#6-personal-memory-the-knowledge-base)
7. [Quality and security: what is controlled](#7-quality-and-security-what-is-controlled)
8. [Models and cost](#8-models-and-cost)
9. [Getting started](#9-getting-started)
10. [Limits and honesty](#10-limits-and-honesty)
11. [How to measure the benefit: pilot proposal](#11-how-to-measure-the-benefit-pilot-proposal)
12. [Appendices: glossary and folder map](#12-appendices)

---

## 1. Executive summary

This repository does not contain the product. It contains the **way of working**. It is a workspace that surrounds the product
repositories and teaches an AI agent (Claude Code) the complete process of a ticket: read it in ClickUp, plan, implement,
verify, commit, test in the IOP environment, open the PR to `dev` and leave the comment in ClickUp.

Each step of the process is a **skill**: a recipe the developer invokes by typing `/name`. Behind it there is a local, personal
knowledge base (each developer builds up their own with their tickets), a set of quality rules the agent always reads, and
automatic guards that prevent dangerous actions.

**One or several repositories: the list is open.** Today three projects are configured (`web-ui`, `app-api` and `aix-ai-api`)
only because the initial setup started with those. It is not a limit: the list lives in a file (`workspace.json`) and more
repositories can be added. Each person chooses how many to work with, even just one. A task almost never lives in a single
layer; if the system covers the task's repositories, the plan is made once, consistently (see §3.6).

### What changes for the person developing

- **You do not start from scratch.** When a ticket is opened, the agent has already read the ticket, its comments, the attached
  images and previous plans. The context is gathered once and kept.
- **The process is always the same.** Branches, worktrees, dependencies, commit messages, PR text and ClickUp comment come out
  in the same format on every ticket, regardless of who does them.
- **Verification is not forgotten.** Types, lint, tests, build and application startup are part of the flow.
- **There is memory.** Everything decided in previous tickets can be searched: what was done, who changed it and why.
- **The human decides what matters.** The agent proposes and executes, but it does not push to `dev` or `production` on its
  own, and writes to ClickUp go through confirmation.

> **Central message.** AI on its own does not speed things up reliably: each person asks it for different things, in different
> ways and without memory. AI with a defined process, memory and limits does become repeatable. That is the value of this
> repository.

### What exists today

| Item | Count | What it is |
|---|---|---|
| Skills | 41 | Steps of the process invoked with `/name` |
| Sub-agents | 3 | Specialized helpers: `explorer`, `implementer`, `reviewer` |
| Support scripts | 16 | Python pieces (cross-platform) used by the skills and hooks |
| Security hooks | 3 | Automatic protections: heavy commands, ticket paths, session start |
| Quality rules | 9 | Standards the agent always reads: style, lint, quality, branches, deployment… |

## 2. Where the time goes on a ticket

A development ticket is rarely lost in writing the code itself. The time is spread across tasks around the code:

| Where time is lost | What normally happens | What this repository does |
|---|---|---|
| Gathering context | Open ClickUp, read comments, look at images, check whether someone touched this before. | `/ticket-create` and `/ticket-sync` bring everything into the knowledge base. `/ticket-search` searches previous tickets. |
| Understanding where to make changes | Go through several repositories to locate files, patterns and conventions. | `/plan-analyze` produces a plan based on the real code; the `explorer` agent reads in bulk without filling the conversation. |
| Git ceremony | Create a branch, prepare the worktree, install dependencies, name commits and PRs. | `/ticket-create`, `/git-commit`, `/deploy-dev` do it in the agreed format. |
| Verification | Remember to run types, lint, tests and build; wait; interpret the result. | `/check` and `/check-full` run them serially, with memory and temperature limits, and fix simple errors. |
| Communication | Write the ClickUp comment, the PR text, the documentation. | The agent drafts them from the ticket, the plan and the commits; the person approves them. |
| Switching tickets | Return to a ticket after days and rebuild where you were. | One session per ticket (`./aix CODE`): the state lives in the database and the session resumes. |
| Handing work to someone else | Explain by chat what was done and why. | `/db-export` packs the tickets into a ZIP; `/db-import` merges them into the other person's knowledge base. |
| Using AI without structure | Everyone writes their own prompt, results vary and nothing is remembered. | Fixed skills, rules that are always read and a searchable memory of one's own tickets. |

> These are the areas where time usually concentrates, not measurements of our own. §11 proposes how to measure the real effect.

## 3. The core idea: AI with process

The repository relies on four pieces working together. None is sophisticated on its own; the value is in combining them.

### 3.1 Skills: the process as a recipe

A skill is a document that describes a step of the process precisely: what to read, what to run, what to ask, what never to do
and how to finish. Typing `/plan-run` authorizes the skill to do what it defines, and nothing more. Skills can be chained:
`/deploy-iop` ends on its own with the ticket comment, without having to ask for it separately.

### 3.2 Sub-agents: helpers with a specific job

| Sub-agent | Model | Purpose |
|---|---|---|
| `explorer` | Haiku 4.5 | Read-only lookups: where something is defined or used, tracing a flow across repos, reading long files or logs, searching the history. Returns a short answer with paths and lines. |
| `implementer` | Sonnet 5.5 | Edits the code for one unit of the plan inside the ticket's worktree. It does not run builds, tests or git: it reports exactly what changed. |
| `reviewer` | Opus 5.5 | Independent, read-only review of a ticket's change, with findings ordered by severity, file and line. Only when requested. |

The separation matters: whoever edits does not verify, and whoever verifies does not edit. The orchestrator (the main
conversation) runs the heavy checks, one at a time.

### 3.3 Knowledge base: the memory

A local database (SQLite) stores every document of every ticket with its revision history: the ticket, plans, comments, commit
notes, PR texts, reviews and the description of images. It is the **only** store for those documents. It is searched by text,
and `/ticket-search` cross-checks the result with git history to find out who changed something. Details in §6.

### 3.4 Guards: the automatic limits

Hooks are programs that run before each relevant action of the agent. They rewrite a heavy command so it goes through the
resource protector, block edits outside the active ticket's worktree (and any markdown written into a ticket folder, since
documents live in the database), and warn if the database has problems. They do not depend on the agent "remembering": they
always run. Details in §7.

### 3.5 One session per ticket, one worktree per repository

`./aix AIBL-123` opens (or resumes) that ticket's session. The ticket's code lives in git worktrees in
`.agents/tickets/AIBL-123/code/<repo>/`: each ticket has its own isolated copy of each repository, with its dependencies. The
main checkouts keep only `dev` and `production`. This way you can work on several tickets without them stepping on each other.

### 3.6 One task, several repositories: a single plan

A product task may require a new field in the API, the logic that processes it in a service and the screen that displays it.
Those layers live in different repositories. This workspace treats the ticket as a unit, even if it touches several repositories.

| If each layer is worked on separately | With the ticket as a unit (this repository) |
|---|---|
| One plan or one agent per repository, with no shared view. | A single plan for the whole ticket, made with the code of all the repositories involved in view. |
| The changes in each layer may not fit together (names, contracts, order). | The plan defines the contracts and the order between layers before writing code. |
| Context has to be handed from one agent or person to another. | The context lives in a single session and in the knowledge base. |
| Each repository is verified and delivered separately, unaware of the rest. | Each changed repository is verified, delivered in the agreed order, and the ticket comment describes the whole. |

In practice:

- `/ticket-create` creates a worktree for each chosen repository; `/ticket-add-project` adds another later if the plan discovers it is needed.
- `/plan-analyze` generates a single plan covering all the ticket's repositories; `/plan-run` executes it unit by unit and verifies the whole.
- `/check` and `/check-full` apply to each repository that has changes. `/deploy-dev` opens one PR per repository with changes, in the configured order, and publishes a single comment.
- `/deploy-iop` deploys the union of the repositories: the ticket's repositories are the ones merged in that run, and the rest of the catalog stays on `dev`.
- A ticket that touches only one repository works exactly the same, with no extra forms: with a single project present, the system does not ask which one to use.

## 4. The life of a ticket, step by step

The table shows the complete path. You do not need to go through all of it every time: each skill is independent, and you use
the ones the ticket needs.

| # | Step | Skill | What it does | What it avoids |
|---|---|---|---|---|
| 1 | Open | `./aix CODE` | Opens or resumes the ticket's session, pinned to that ticket. If the ticket does not exist it offers to create it; if it was closed it offers to **recover** it. | Mixing tickets and losing the thread. |
| 2 | Create | `/ticket-create` | Brings the real ticket from ClickUp (read-only), analyzes new images, creates the `<type>/<CODE>` branch from `origin/dev` in a worktree per repository and installs their dependencies. | Copying the ticket by hand, preparing branches, installing dependencies. |
| 3 | Prepare | `/ticket-prepare` | Estimates points and time, saves them and uploads them to ClickUp, and leaves the kickoff comment. | Estimating without context and forgetting to update the status. |
| 4 | Plan | `/plan-analyze` | Generates a complete plan based on the real code, with a prior feasibility check. Each previous plan is kept as a revision. | Starting to code without knowing what to touch. |
| 5 | Implement | `/plan-run` | Splits the plan into units edited by the `implementer`, verifies serially and ends with an automatic review until ✅ LGTM. Moves the ticket to "in progress". It does not commit. | Forgetting a point of the plan; not reviewing one's own change. |
| 6 | Verify | `/check`, `/check-full` | `check` is the fast gate (types, lint, related tests). `check-full` adds the production build and the real startup of the application. | "It compiles" being mistaken for "it starts". |
| 7 | Commit | `/git-commit` | Writes messages in Conventional Commits, one per repository, saves them and shows them in full for approval. Checks the git identity before committing. | Inconsistent messages or the wrong author. |
| 8 | Test | `/deploy-iop` | Pushes the branches to the personal integration branch in IOP, runs the pre-checks, deploys, comments on the ticket and, if it can be validated, moves it to testing/QA. | Manual steps that are easy to forget in the sandbox. |
| 9 | Deliver | `/deploy-dev` | Generates the documentation if missing, syncs with `dev`, runs `check-full`, pushes the branch, creates and completes the PRs in the set order and publishes the comment with the "deployed to dev" status. | Pushing with documentation pending or with an outdated `dev`. |
| 10 | Close | `/ticket-close` | Verifies the branch is on the remote, removes the worktrees and archives the ticket. Branches are kept. | Losing unpushed work or leaving clutter behind. |

### And in between

- `/ticket-sync` and `/ticket-scan`: see what changed in ClickUp (new comments, status changes, assigned tickets) and act accordingly.
- `/git-sync-from-dev`: bring the latest from `dev` into the ticket's branch without losing work, resolving conflicts.
- `/ticket-search`: before rewriting something, check whether another ticket touched it and what it decided.
- `/deploy-iop-status`: diagnose the IOP environment (services, restarts, databases) and propose the fix.
- `/deploy-prod`: prepare the release through the `release/<date>` branch and create the PRs to `production`. The agent never approves or completes them.
- `/knowledge-add`: feed the memory with what is not in ClickUp (daily and weekly calls, PDFs, notes). Tickets mentioned there reach `/ticket-create`, `/plan-analyze`, `/ticket-view` and `/ticket-search` as prior context.
- `/db-export` and `/db-import`: hand tickets to another developer (or move to another machine) as a ZIP that is **merged**, never replaced (see §6.4).

### Fake tickets: local-only work with no ClickUp task

Sometimes the work does not belong to any ClickUp ticket: an error caused by several tickets and nobody knows which, or a fix
that fits none of them. For that, `./aix <CODE> --fake` creates a **fake ticket**:

- It is created and worked exactly like a real one (record in the database, worktrees, plan, commits, PRs, IOP).
- It **never touches ClickUp**, even if asked: no pull, no push, no comments, no status changes. The database flag makes the
  sync command refuse (exit 5), the session hook tells the agent so, and the skills skip every ClickUp step.
- The code can be anything, but **it must not be a real ticket code**, neither in the local database nor in ClickUp (even a
  ticket that is not ours or not yet created locally). This is checked before creating it.
- Instead of pulling from ClickUp, the creation asks for the context (title, goal, type, requested by, affected URL and,
  optionally, the real tickets it relates to, whose documents are read as context). Sprint points, estimate and ClickUp link
  are skipped because they make no sense.
- Fake tickets are not included in `/db-export` unless `--include-fake` is given.

### A sample day (illustrative)

The example is a typical sequence, not a measured case:

1. In the morning: `./aix AIBL-321`. The agent summarizes the ticket, its images and the client's latest comment.
2. `/ticket-search` shows that an earlier ticket already solved a similar case in `app-api`; the approach is reused.
3. `/plan-analyze` proposes the plan. The person reads it, adjusts it and gives the go-ahead.
4. `/plan-run` implements and verifies. The person reviews the diff and asks for a specific change.
5. `/git-commit` and `/deploy-iop`: the QA team tests in the sandbox, with the comment already published on the ticket.
6. `/deploy-dev` opens the PR; human code review remains mandatory.

## 5. Tool catalog

### 5.1 Skills by area (41)

**Reading a ticket (9)**

| Skill | What it is for |
|---|---|
| `/ticket-view` | Shows the ticket: fields (status, points, estimate) and summary, with its revisions. |
| `/ticket-comments` | Lists and reads the comments; `--last` the most recent, `--all` all of them. |
| `/ticket-plans` | Current plan and all previous plans. |
| `/ticket-commits` | Commit index per repository and the notes for each one. |
| `/ticket-docs` | The task documentation (manual actions, technical behavior, test guide). |
| `/ticket-prs` | Texts of the ticket's pull requests. |
| `/ticket-reviews` | Saved code reviews. |
| `/ticket-attachments` | Attachments and images with their context text. |
| `/ticket-search` | Searches the history of all your tickets (open and closed) and cross-checks authorship with git. |

**Ticket lifecycle (6)**

| Skill | What it is for |
|---|---|
| `/ticket-create` | Creates the ticket record (from ClickUp, or from your input with `--fake`) and its worktree per repository. On a closed ticket it recovers it. |
| `/ticket-add-project` | Adds another repository to a ticket when the plan discovers it is needed. |
| `/ticket-prepare` | Estimated points and time, uploaded to ClickUp, plus kickoff comment (not for fake tickets). |
| `/ticket-sync` | Brings changes from ClickUp (read-only by default); uploading requires confirmation (never for fake tickets). |
| `/ticket-scan` | Report of what changed in your ClickUp tickets, with the recommended action for each. |
| `/ticket-close` | Closes the ticket, verifying the work is on the remote. |

**Writing (3)**

| Skill | What it is for |
|---|---|
| `/ticket-write-comment` | Drafts the ClickUp comment with continuity from previous ones; it is approved and published with confirmation. |
| `/ticket-write-docs` | Generates the complete task documentation from the ticket, plans and comments. |
| `/ticket-analyze-image` | Analyzes each image on the ticket and saves a context text; raw images are not opened again. |

**Planning, implementing and reviewing (3)**

| Skill | Model | What it is for |
|---|---|---|
| `/plan-analyze` | Opus 5.5 | Detailed plan grounded in the code, with a feasibility check. |
| `/plan-run` | Opus 5.5 | Executes the plan by units with sub-agents, verifies and reviews until LGTM. |
| `/plan-review` | Opus 5.5 | Checks that the plan was fulfilled 100%, the code quality and the errors caused by the change. |

**Quality (2)**

| Skill | What it is for |
|---|---|
| `/check` | Fast gate while iterating: `web-ui` (tsc + related vitest), `app-api` (build + related jest + scoped eslint), `aix-ai-api` (ruff + scoped pytest). Fixes errors for up to 3 attempts. |
| `/check-full` | Final gate before commit or PR: the above, plus `next build` and the real startup of the application. |

**Git (4)**

| Skill | What it is for |
|---|---|
| `/git-commit` | Commit messages per repository; offers to save, save and commit (recommended) or save, commit and push the branch. |
| `/git-sync-from-dev` | Brings `origin/dev` into the ticket's branch. |
| `/git-sync-repos` | Brings local `dev` and `production` up to date with the remote, fast-forward only. |
| `/git-cleanup` | Deletes local branches of closed tickets after checking they are pushed and with confirmation. Never deletes remote branches. |

**Deployment (5)**

| Skill | What it is for |
|---|---|
| `/deploy-iop` | Sends the ticket to the personal IOP sandbox; with `merge-only` it combines several tickets and deploys only the last one. |
| `/deploy-iop-status` | IOP environment health: services, restarts, databases; wakes it up if it is asleep. |
| `/deploy-iop-sync-from-dev` | Returns the IOP branches to `dev` or reverts to the last viable point if a deployment fails. |
| `/deploy-dev` | PR to `dev` with documentation, sync and final gate, plus comment and status in ClickUp. |
| `/deploy-prod` | Release through the `release/<date>` branch and PRs to `production`, which are created but never approved or completed. |

**Workspace, database and utilities (7)**

| Skill | What it is for |
|---|---|
| `/workspace-setup` | Prepares a new machine: Python, Node, clickup-cli and utilities, without asking for passwords in the chat. |
| `/workspace-add-project` | Clones the projects to be used, prepares their branches and sets the local git identity. |
| `/workspace-doctor` | Checks tools, credentials and projects; offers to repair whatever fails. |
| `/db-health` | Health of the knowledge base and its backups; restores the latest healthy one if needed. |
| `/db-export` | Packs tickets (all documents with their revision history, images and sync state) into a ZIP. Codes given → those tickets; no codes → all. |
| `/db-import` | Merges a transfer ZIP into your knowledge base (`--list` and `--dry-run` preview it first). |
| `/knowledge-add` | Adds general knowledge — a Teams call transcript, a PDF, a document or a note: stores the raw source and an English digest with every ticket mentioned (yours or not), decisions, action items and open questions. |
| `/knowledge-view` | Lists, searches and reads the general knowledge; `--ticket <CODE>` shows what it says about a ticket. |
| `/usage-report` | How much Claude Code has spent today and on previous days, with alerts for sessions that are too large. |

### 5.2 Support scripts

All are written in Python using only the standard library, to work the same on Linux, macOS and Windows. The user does not run
them: the agent uses them.

| Script | What it does |
|---|---|
| `aix.py` (`aix`, `aix.ps1`) | The launcher: opens or resumes a ticket's session, sets the active ticket, offers to create a missing ticket or recover a closed one, handles `--fake`, and starts a new session if the previous one is too large. |
| `kdb.py` | The knowledge base: create/read/write documents with revisions, search, close/reopen, fake-ticket checks, general knowledge (calls, PDFs, notes: add, index, link), ZIP export/import, backups, diagnostics, ClickUp synchronization. |
| `ticket-sync.py` | The connection with ClickUp: brings the ticket, comments and attachments; publishes comments and status with confirmation. Only reachable through `kdb.py sync-run`. |
| `safe-run.py` | Runs a heavy command under a global lock, with temperature, memory and time limits. Ends with a `VERDICT=OK EXIT=n` line. |
| `heavy-guard.py` | Hook that automatically wraps heavy commands and denies mixed commands and direct installs. |
| `ticket-path-guard.py` | Hook that prevents editing outside the active ticket's worktree, and markdown files inside ticket folders. |
| `claude-session-start.py` | Start hook: announces the adopted ticket (and whether it is closed or fake) and warns if the database has problems. |
| `workspace.py` | Project list, diagnostics (doctor), developer identity and notes on what was discovered on each machine. |
| `workspace-setup-deps.py` | Installs a worktree's dependencies from its own lock files. |
| `azure-git-auth.py` | Configures git to use the Azure DevOps token without it appearing in the URL or the conversation. |
| `azure-pr.py` | Creates and completes PRs in Azure DevOps. |
| `app-smoke.py` | Actually starts the application to confirm that it not only compiles. |
| `cost-report.py` | Calculates the estimated spend from the local usage records. |
| `ticket-session.py` | Resolves the ticket bound to the current session. |
| `aix-root.py` | Resolves the workspace root for the launchers and shell wrappers. |
| `build-overview-docx.py` | Rebuilds this overview as `workspace-overview.docx` from its markdown source. |

### 5.3 Quality rules the agent always reads

| Rule | Content |
|---|---|
| `code-style-guide` | Code style for TypeScript and Python. |
| `lint-policy` | No suppressions: no `as any`, `@ts-ignore`, `# noqa`; the cause is fixed. |
| `quality-standards` | Quality standards, Conventional Commits and valid scopes. |
| `execution-limits` | How and when to run heavy commands. |
| `git-branches` | Branch model: `<type>/<CODE>`, `iop/<user>`, `dev`, release. |
| `deployment-iop` | Deployment model: IOP for testing, `dev` as the final step, `production` only through a release. |
| `api-cors-403` | Checklist for CORS and presigned URLs: the 403 error that appears only in the browser. |
| `scripts-pattern` | Two-part script pattern for `app-api`: local command + server endpoint. |
| `agent-rtk` | How to compact command output to save context. |

### 5.4 External integrations

| Integration | Purpose |
|---|---|
| ClickUp (`clickup-cli`) | Read tickets, comments and attachments; publish comments and statuses, always through `kdb.py sync-run`. |
| Azure DevOps | Repositories and pull requests, with a token that lives only in a protected local file. |
| IOP (MCP server) | Per-developer sandbox environments: branches, deployments, status, logs, variables and databases. |
| codegraph (MCP server) | Queries of symbols, callers and dependencies over TypeScript/TSX, without reading whole files. |
| rtk | Compacts command output to spend less context. |

## 6. Personal memory: the knowledge base

The work on a ticket produces a lot of useful text that is normally lost: why an approach was chosen, what was discarded, what
the client said, what was tested. Here it is kept and can be consulted.

### 6.1 What it stores and whose it is

The knowledge base is personal: it lives on each developer's disk, is excluded from git and is not synchronized between
machines. When the workspace is installed it starts empty and fills up with the tickets that person works on. It is the **only**
store of ticket documents: the database alone decides whether a ticket exists and whether it is open or closed. The folders
under `.agents/tickets/` hold only the code worktrees and the attachment files (images and other binaries), never documents.

| Document type | What it is useful for later |
|---|---|
| Ticket | The fields and summary as they were in ClickUp. |
| Plans (with their revisions) | How it was decided to solve the task and how the plan changed. |
| ClickUp comments | The conversation with the client and QA, with continuity. |
| Commit notes | What was changed in each repository and why. |
| Pull request texts | What was delivered to `dev`. |
| Image context | Description of each attached screenshot, so it does not have to be opened again. |
| Task documentation and code reviews | Manual tests, technical behavior and review findings. |

Sharing with the team still goes through the usual channels: ClickUp, the PRs and the published comments. The knowledge base is
each person's working memory (and §6.4 covers handing tickets over on purpose).

### 6.2 What it enables

- **Search before writing:** "did anyone solve something similar?", "what did ticket X decide about this module?". `/ticket-search` answers and cross-checks authorship with git.
- **Resume effortlessly:** open a ticket days later and find the plan, the latest comment and the commit notes instantly.
- **Change history:** each document keeps all its revisions; old plans are not lost when a new one is made.
- **Learn from your own work:** the more it is used, the more useful the search becomes.

### 6.3 How it is protected

- **Concurrency control:** if two processes try to modify the same document, the second detects the conflict and resolves it.
- **Append-only revisions:** nothing is truly overwritten.
- **Integrity check** at the start of each session. A damaged database is never written to and never copied over the good backups.
- **Automatic backups** (compressed snapshots in the git-ignored `.agents/backups/` folder): one per day, plus one before every operation that
  changes the structure (creating, closing, reopening a ticket and importing a ZIP). The latest 14 are kept.
- `/db-health` diagnoses and restores the latest healthy backup if something gets damaged; the damaged file is kept.
- The database lives on a local disk, is not versioned in git and must not be put on a network or synchronized folder.

### 6.4 Handing tickets over: export and import

Sometimes work has to pass to another person (vacations, a shared problem) or move to another machine.

- `/db-export <CODE …>` packs those tickets; with no codes it packs all of them. The ZIP contains every document with its full
  revision history, the sync state and the attachment files, and it is saved in the git-ignored folder `.agents/transfer/`.
  Fake tickets are left out unless `--include-fake` is given.
- `/db-import <file>` **merges**: it behaves the same for one ticket or a hundred. A ticket that does not exist is created; if the
  incoming history continues the local one, the new revisions are appended; if the local copy is ahead, it is kept; if both
  diverged, the local text is kept and the incoming one is stored as `conflicts/<time>/<document>` for you to review. Two
  attachments with the same name but different content are both kept. A backup is taken before a real import.
- The commit index (`commits.md`, which says which commits belong to the ticket) is never a conflict: if both sides added
  commits, the two lists are **united** (same SHA counted once, per repository) and stored as a new revision.
- The ZIP carries no code: the code lives in the `<type>/<CODE>` branches, which the other person gets from `origin` (push it first).
- The ZIP holds ticket content (comments, images): send it only through a channel you trust and never commit it.

### 6.5 General knowledge: what is not in ClickUp

Much of what matters is said, not written in a ticket: the daily and weekly calls, a PDF someone sends, a note. `/knowledge-add`
takes such a source (a Teams `.vtt` or `.docx` transcript, pasted text, a PDF, a document) and stores it as a record `KN-<hash>`
in the same knowledge base, in two parts: the **raw source** and a **digest** written in English (summary, every ticket
mentioned, decisions, action items, people, open questions).

- **People rarely say ticket codes, they say what the work does.** So the digest is organized by **topic**, and the agent matches each
  topic to your tickets by meaning (against a catalog of what each ticket does), with a confidence (high/medium/low) and the reason.
  Topics that match none of your tickets are kept anyway, so what was said about someone else's work survives a handover.
  "Mine" uses your IOP identity plus your name as it appears in transcripts (asked once, then remembered).
- **Finding the context of a ticket is a judgment, not a code lookup.** `/ticket-create`, `/plan-analyze` and
  `/knowledge-view --ticket` make the agent read the ticket, scan a compact index of the stored calls and documents, read the ones
  that could bear on it (same feature, same symptom, same people, a decision that constrains it) and report what applies and how
  sure it is — even if the ticket is never named. A ticket created after the call finds its context the same way. Confirmed links are
  stored. `/ticket-view` stays quick and only shows links already confirmed.
- **Where it shows up**: `/ticket-create`, `/plan-analyze` and `/ticket-view` list what the stored sources say about the ticket;
  `/ticket-search` finds it with the rest of the history; `/knowledge-view` browses it.
- **Same source twice is the same record** (identified by its text), so a transcript pasted again is not duplicated.
- **Sharing**: `/db-export --include-knowledge` adds it to the ZIP, `--knowledge-only` exports only it, and `--no-raw` ships the
  digests without the raw transcripts. It is merged on import like tickets, and never listed as a ticket.
- Search is by words (full text and substrings), not by meaning. The structure leaves room to add semantic (vector) search later.

## 7. Quality and security: what is controlled

An agent that runs commands needs limits. These are the ones in force and how they are applied.

| Risk | Control | How it is applied |
|---|---|---|
| A heavy command brings the machine down | Only one heavy command at a time, with memory, temperature (Linux) and time limits | `heavy-guard` hook + `safe-run`; if something ends with code 137/134/139 it is considered killed and the agent stops |
| Editing the wrong ticket or the main checkout | Edits happen only inside the active ticket's worktree | `ticket-path-guard` hook |
| Pushing to `dev` or `production` by accident | The agent only pushes the ticket's branch, the personal IOP branch or the release branch; never `dev` or `production` | Git rules and per-skill authorizations |
| Approving a release without human eyes | PRs to `production` are created but not approved or completed | Design of `/deploy-prod` |
| Writing to ClickUp by mistake | Writes require confirmation; the text is shown in full before approval. Fake tickets can never reach ClickUp | `/ticket-write-comment`, `/ticket-sync`, fake flag in `kdb.py sync-run` |
| Leaking credentials | The Azure token lives only in a local file with 600 permissions; the ClickUp one, in the `clickup-cli` store; passwords never go through the chat | Rules and doctor checks |
| Commits with the wrong identity | The identity comes only from the IOP server (`whoami`) and is written to each repository's local configuration, never the global one | `workspace.py identity`, `/git-commit` |
| "Fixing" an error by silencing it | Suppressions are forbidden (`as any`, `@ts-ignore`, `# noqa`…) | `lint-policy` rule |
| "It compiles" passing for "it works" | Real application startup as a quality gate | `/check-full` + `app-smoke` |
| Sub-agents running heavy commands | Forbidden: they report the command and the orchestrator runs it | `heavy-guard` and sub-agent rules |
| Losing the knowledge base | Integrity check, daily and pre-change backups, restore | §6.3, `/db-health` |
| Ticket content leaving by accident | Transfer ZIPs are written to a git-ignored folder with restrictive permissions; the import blocks path traversal and verifies checksums | `kdb.py export-zip` / `import-zip` |
| The human stays in the loop | The plan is read and approved. The diff is reviewed. Commit messages, PR texts and comments are approved on screen before being used. Code review by a person remains part of the process: this repository complements it, it does not replace it. | — |

## 8. Models and cost

Not every step needs the most powerful model. The repository assigns each job to the right model:

| Job | Model | Reason |
|---|---|---|
| Day to day: prepare, comment, verify, git | Sonnet 5.5 | Fast and sufficient for bounded tasks |
| Plan, plan execution, review, hard debugging | Opus 5.5 | Deeper reasoning where a mistake is expensive |
| Explore and read in bulk (read-only) | Haiku 4.5 | Cheap for mechanical tasks that do not edit |

**Measures to control spend**

- One session per ticket and short conversations: what matters lives in the database, not in the conversation history.
- `./aix` starts a new session when the previous one exceeds about 150,000 tokens, because each message in a huge session costs much more.
- Automatic context compaction and a one-hour instruction cache.
- Command output compacted with `rtk` and heavy reads delegated to the `explorer`.
- `/usage-report` shows the spend per session and warns about sessions that are too large.

The repository uses only Claude, within the list of models allowed by the organization. The authority on spend is the
organization's usage dashboard.

## 9. Getting started

### 9.1 Requirements

- Access to Claude Code with the models allowed by the organization.
- Python 3.9 or higher and Git. The `aix` launcher checks this and explains what to do if something is missing.
- Node and npm, and `clickup-cli` (installed by `/workspace-setup`).
- The Azure DevOps token in `~/.config/azure/pat` (each person creates it; it is never written in the chat) and the ClickUp session started with `clickup-cli`.
- Authentication of the IOP MCP server (with `/mcp`), which provides the user and the git identity.

### 9.2 First time on a machine

| Step | What is done | Result |
|---|---|---|
| 1 | Clone the workspace repository and open `claude` in that folder (or run `./aix`). | The agent loads the rules and the skills. |
| 2 | `/workspace-setup` | Installs whatever is missing on the machine and checks the credentials. |
| 3 | `/workspace-add-project` | Clones the chosen projects (one, several or all), prepares `dev` and `production`, installs dependencies and sets the local git identity. |
| 4 | `/workspace-doctor` | Confirms everything is ready, or proposes how to repair what is not. |

### 9.3 Daily use

`./aix CODE` opens the ticket (`./aix CODE --fake` for a local-only fake ticket); then, the skills of the cycle (§4) as needed.
The user does not run scripts: they type `/skill` and answer the questions that appear. The commands and their order are
described in `README.md`.

> **Tip for a pilot.** Start with a small ticket: `/ticket-create`, `/plan-analyze`, `/plan-run`, `/check` and `/git-commit`.
> Those five skills already show the value; deployment and comments are added later.

## 10. Limits and honesty

For the team to trust the tool, it is also worth saying what it does not do or what is not yet proven.

| Limit | Detail |
|---|---|
| Verified only on Linux | macOS and Windows are designed and written to work (standard Python, `aix.ps1`), but have not been tested. A checklist exists in `.agents/tests/cross-platform.md`. |
| Does not replace human review | The agent can make mistakes, propose something that compiles but is not what was wanted, or misread a requirement. The plan, the diff and the code review remain with people. |
| Benefits are not yet measured | There is qualitative evidence and real tickets worked with this process by whoever set it up, but no formal measurement of time saved. §11 proposes how to obtain it. |
| Dependence on external services | It needs Claude, ClickUp, Azure DevOps and IOP. If any of them goes down, part of the flow stops; the skills warn and do not invent data. |
| Learning curve | You need to know the skills and get used to reading plans and approving texts. The README and `/workspace-doctor` help, but there is a first week of adjustment. |
| Skills are living code | They can have bugs, like any tool. Bugs are reported and fixed in the repository, and the fix reaches everyone. |
| The memory is local | The knowledge base and its automatic backups live on each person's machine and are not synchronized. Tickets can be moved on purpose with `/db-export` and `/db-import`; the backups are not copied to another machine automatically. |
| Knowledge search is by words | Searching the general knowledge finds text, not meaning; digests are written by the agent and can miss or misread something, so the raw source is kept next to them. |
| Claude only | The organization allows only Claude models; there is no plan B with another provider. |
| Usage cost | Each session consumes tokens. There are measures to contain it (§8), but careless use of long sessions costs more. |

## 11. How to measure the benefit: pilot proposal

Before repeating that "this is faster", it is worth checking it with data. A short, comparable pilot is proposed.

### 11.1 What to measure

| Metric | How it is obtained |
|---|---|
| Total time per ticket (from assigned to PR to `dev`) | ClickUp and PR dates; compare with tickets of similar points. |
| Preparation time (context, plan, branch, dependencies) | Note taken by the person at the start and end of that phase. |
| Back-and-forth in code review | Number of comments or PR cycles. |
| Defects found in QA or in IOP | Reports linked to the ticket after the PR. |
| Estimate versus actual | Points and estimated time (recorded in `/ticket-prepare`) versus what happened. |
| The person's perception | One short question when closing each ticket: what helped and what got in the way. |
| AI spend | `/usage-report` per ticket and per week. |

### 11.2 How to organize the pilot

1. **Duration:** two weeks.
2. **Participants:** 2 or 3 people who currently take the longest, with tickets of comparable size.
3. **Baseline:** the same people's recent tickets, worked as usual.
4. **Support:** an initial one-hour session (§4 and §9) and a channel for questions.
5. **Wrap-up:** a half-hour meeting to review the metrics and decide what to adjust or whether to extend it to everyone else.

> **How to read the results.** If preparation time and code-review back-and-forth go down without defects going up, the process
> adds value. If total time does not improve, the data will show at which step the bottleneck is; the cause is usually a skill
> that can be improved, not the person.

## 12. Appendices

### A. Glossary

| Term | Meaning |
|---|---|
| Agent | AI program (Claude Code) that reads files, runs commands and edits code following instructions. |
| Skill | Recipe for a step of the process, invoked with `/name`. |
| Sub-agent | Specialized helper with its own job and model. |
| Hook | Program that runs automatically before or after an agent action, to watch over it. |
| Worktree | Additional, isolated working copy of a git repository, in its own folder and branch. |
| Knowledge base | Local, personal database with each developer's ticket documents and their revision history. |
| Fake ticket | A local-only ticket (`./aix CODE --fake`) for work with no ClickUp task; ClickUp is never read or written for it. |
| General knowledge | Calls, PDFs, documents and notes stored as raw source plus digest (`KN-…` records), searchable and shareable. |
| Transfer ZIP | The file `/db-export` produces and `/db-import` merges, to hand tickets over. |
| IOP | Per-developer sandbox environment, in the cloud, where the change is tested before sending it to `dev`. |
| MCP | Protocol for connecting external tools to the agent (IOP, codegraph). |
| Release | Promotion from `dev` to `production` through a `release/<date>` branch; not done per ticket. |
| PAT | Personal access token for Azure DevOps. |

### B. Folder map

| Path | Content |
|---|---|
| `CLAUDE.md` | Entry point: non-negotiable rules, tickets, projects, models. Read first. |
| `README.md` | Workspace usage guide. |
| `workspace-overview.docx` | This document: the whole picture; kept up to date as the workspace evolves. |
| `workspace.json` | Open list of the projects that can be added (three today; more can be added). |
| `.claude/skills/` | The 41 skills. |
| `.claude/agents/` | The 3 sub-agents. |
| `.claude/settings.json` | Security hooks and permissions. |
| `.agents/rules/` | Always-on quality rules. |
| `.agents/docs/` | Design decisions, verified facts about the environment, IOP documentation, and the markdown source of this document. |
| `.agents/scripts/` | Python support scripts. |
| `.agents/templates/` | Ticket, plan and PR templates. |
| `.agents/tests/` | Script tests and the checklist for macOS and Windows. |
| `.agents/tickets/` | Worktrees and attachment files for each ticket (local, not versioned). |
| `.agents/db/` | Knowledge base (local, not versioned). |
| `.agents/backups/` | Automatic knowledge-base backups, the latest 14 (local, not versioned). |
| `.agents/transfer/` | Transfer ZIPs created by `/db-export` (local, not versioned). |
