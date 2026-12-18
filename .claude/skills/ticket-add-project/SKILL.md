---
name: ticket-add-project
description: Adds ONE more repo (project) to the adopted ticket — creates its work-branch worktree at .agents/tickets/<CODE>/code/<repo>/ from the fresh origin/dev and installs its dependencies. For a ticket whose plan turned out to need a repo that was not chosen at ticket-create.
argument-hint: "[<repo>] [plan-only]"
disable-model-invocation: true
---

# ticket-add-project — add a repo to an existing ticket

Ticket resolved at load: !`python3 .agents/scripts/ticket-session.py get 2>/dev/null`
Arguments: $ARGUMENTS

NEW skill. `ticket-create` creates worktrees only for the repos the developer chose; this adds ONE more later, using the
same steps as `ticket-create` §4–§5 for a single repo.

> **🌐 LANGUAGE**: chat and forms follow the user's language (English by default). Anything written to a file is in English.

**🚩 PROHIBITED**: never `git push`; never switch the main repo's branch; never touch another ticket; never install
anything except through `workspace-setup-deps.py`.

**⚠️ AUTHORIZED GIT (only inside this skill)**: `fetch`, `worktree add --no-track` for the chosen repo.

- **`plan-only`**: do §1–§2 and report what would be created; no question, no worktree, no install.

## 1. Ticket and candidates

The ticket is the adopted one (resolved above); none → ask which `<CODE>` (never guess) and run
`python3 .agents/scripts/kdb.py ensure <CODE>`.
Candidates = projects present on this machine (`python3 .agents/scripts/workspace.py list --present`) that do NOT yet have
`.agents/tickets/<CODE>/code/<repo>/`. None → say so (if a project is missing from the machine: `/workspace-add-project`) and stop.

## 2. Which repo

`$ARGUMENTS` names a candidate → use it. Exactly one candidate → use it, no question. Several → `AskUserQuestion`
(single choice, user's language; more than 4: ask in the chat). It adds ONE repo per run.

## 3. Work branch type

Take `<type>` from the branch of an existing worktree of the ticket (`git -C <worktree> rev-parse --abbrev-ref HEAD` →
`<type>/<CODE>`). If the ticket has no worktree yet, confirm `fix` | `feat` with the user (never guess).

## 4. Create the worktree (same as `ticket-create` §4.3)

1. `git -C <repo> fetch origin` (on `Authentication failed`: `python3 .agents/scripts/azure-git-auth.py <repo>`, retry once).
2. Branch `<type>/<CODE>` does not exist → `git -C <repo> worktree add --no-track -b <type>/<CODE> "$PWD/.agents/tickets/<CODE>/code/<repo>" origin/dev`.
   It exists locally → `git -C <repo> worktree add "$PWD/.agents/tickets/<CODE>/code/<repo>" <type>/<CODE>` and
   `git -C <worktree> branch --unset-upstream 2>/dev/null || true`.
3. The main repo stays on its `dev`/`production` branch. Never push.

## 5. Install the dependencies (MANDATORY, alone in its own Bash call)

`python3 .agents/scripts/workspace-setup-deps.py <CODE> <repo>` — heavy and serialized (it takes the global lock). If it
fails, STOP and report the repo and the error. `EXIT=137/134/139` = killed = stop.

## 6. Report (user's language)

Worktree path, branch, dependency install result, and a reminder that the plan (`/plan-analyze`) and
`commits.md` now include this repo.

# IMPORTANT
- Idempotent: an existing worktree is reported and left alone.
- Typing this skill authorizes the worktree creation above, nothing else.
