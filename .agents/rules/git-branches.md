---
trigger: always_on
---

# Git Branches & Flow — one repo per project

Each ticket has its own **work branch per repo**, based on **`origin/dev`**. `dev` is our **final
step** for a ticket (the PR target). `production` is promoted from `dev` by **us**, in **releases**
(`/deploy-prod`), not per ticket. There is **no testing branch and no cherry-picking**: `dev`
only receives PRs of mergeable work.

## Branch model (per ticket, per repo)

| Branch | Naming | Based on | Purpose |
|---|---|---|---|
| Work branch | `<type>/<CODE>` | `origin/dev` | Implementation; goes to `dev` via a PR |
| **IOP integration branch** | `iop/<username>` | `origin/dev` | Per-user sandbox branches (same name in every project); accumulate the tickets merged for IOP |
| **Release branch** | `release/<YYYY-MM-DD>` | `origin/dev` | Product release: `dev` + `origin/production` merged in; goes to `production` via a PR (no ticket) |

- `<type>` = `fix` for bug fixes, `feat` for features/wishlist.
- `<CODE>` = ticket code (e.g. `AIBL-408`).
- Example: `fix/AIBL-408` (only branch).
- `release/<YYYY-MM-DD>` is the ONLY branch that reaches `production`; it is created by
  `/deploy-prod`, never by a ticket.

## Worktrees — where ticket code lives

Ticket code lives in a **git worktree per repo**, OUTSIDE the main repo checkout, at
`.agents/tickets/<CODE>/code/<repo>/`:

- **Main repos** (`web-ui/`, `app-api/`, `aix-ai-api/`) keep ONLY local `dev` and `production`.
  Work branches are NEVER checked out there — only in their ticket worktree.
- All skills operate against `origin/dev`; local `dev`/`production` exist only for the USER's
  manual use.
- Sessions ALWAYS open at the workspace root (never inside a ticket); ticket code is addressed by
  path.
- Create (NO upstream — `--no-track`), from the freshly fetched `origin/dev`:
  ```bash
  git -C <repo> fetch origin
  git -C <repo> worktree add --no-track -b <type>/<CODE> "$PWD/.agents/tickets/<CODE>/code/<repo>" origin/dev
  ```
  Remove: `git -C <repo> worktree remove --force "$PWD/.agents/tickets/<CODE>/code/<repo>"` then
  `git -C <repo> worktree prune`.
  ⚠️ The worktree target MUST be an absolute path (`$PWD` = the workspace root, where the session
  runs): `git -C <repo>` changes the cwd, so a bare `.agents/...` target would be created INSIDE
  the repo. Same rule for `worktree remove`.
- Session memory: `.agents/tickets/<CODE>/.session` (managed by `ticket-session.py`).

### Dependencies in worktrees (`node_modules` / `.venv`)

A worktree does NOT share `node_modules` or `.venv` (git-ignored; each worktree is its own working dir).

- **🚩 BEFORE any build/test/typecheck/lint in a worktree, sync its dependencies from the lockfiles:**
  ```bash
  python3 .agents/scripts/workspace-setup-deps.py <CODE> [repo ...]   # idempotent; pnpm/npm + uv per worktree
  ```
  A missing or stale install produces **misleading failures** — `Cannot find module X`, `ModuleNotFoundError`,
  `TS2307` — that look like broken repo code but are just an incomplete environment. **Never conclude that the
  repo is broken, or that another team's change broke the build, before running this.**
- **Install from the lockfile** — the script above is the only supported way. A `cp -al` hardlink copy
  is at most a cache warm-up and can be **older than the branch's lockfile**: it never replaces the
  install. `/ticket-create` runs the script right after creating the worktrees.
- **🚩 NEVER symlink `node_modules` / `.venv` to a path OUTSIDE the worktree root** (e.g. to the main
  repo's tree): **Turbopack (Next 16 default) rejects external symlinks** and the build fails. The
  script replaces a symlinked tree with a real install.
- Disk is **not** the constraint: a real install costs ~4 GB for the three worktrees, and that is
  intentional (time and correct verification beat disk).

## Branch guards

Every sync/send skill MUST verify its target branch **before mutating** and **ABORT on a
mismatch** — never operate on the wrong branch:

```bash
git -C .agents/tickets/<CODE>/code/<repo> rev-parse --abbrev-ref HEAD   # MUST equal the expected branch
```

| Skill | Expected branch | Action |
|---|---|---|
| `/git-sync-from-dev` | **WORK** `<type>/<CODE>` | merge `origin/dev` INTO it |
| `/deploy-iop` | **WORK** `<type>/<CODE>` (ticket) + **IOP** `iop/<username>` (transient worktree) | merge the ticket into the IOP branch, push, deploy |
| `/deploy-iop-sync-from-dev` | **IOP** `iop/<username>` (transient worktree) | reset/rollback the IOP branches, then deploy |
| `/deploy-dev` | **WORK** `<type>/<CODE>` | sync + `check-full` + push + **create+complete the PR** (merge to `dev`) |
| `/deploy-prod` | **RELEASE** `release/<YYYY-MM-DD>` (transient worktree) | merge `origin/production` in, tag the production checkpoint, push the branch + tag |

If the printed branch is anything else (`dev`, `production`, a detached HEAD, …) **ABORT** — do not
mutate.

## Flow A — test in IOP (the sandbox)

1. `/deploy-iop` merges the ticket's work branch into the **IOP integration branches**
   (`iop/<username>`, same name in every project) and deploys them (see
   `.agents/rules/deployment-iop.md`). The environment URLs are **global per user**
   (`.agents/iop/env.json`) — a ticket has no URL of its own.
2. The team tests in the cloud and gives feedback. There is **no `sync-to-iop`**: the branch is the
   same one used for the PR, so a single `/git-sync-from-dev` keeps it current. Resets/rollbacks go
   through `/deploy-iop-sync-from-dev`.

## Flow B — send the ticket to dev (our final step)

1. **`/git-sync-from-dev`** — merge the latest `origin/dev` INTO the work branch (keep it current).
2. **`/deploy-dev`** — docs gate (`create-docs`) → `/git-sync-from-dev` → `check-full` → push the work
   branch to `origin/<type>/<CODE>` → generate the PR content → **create, approve and complete the
   PR** (target **`dev`**, merge) via `azure-pr.py`.
3. **The ticket is now in `dev`.** Promotion to `production` is NOT part of a ticket: it happens in
   **releases** (`/deploy-prod`, Flow C).

## Flow C — release `dev` to production (product-wide, not a ticket)

1. **`/deploy-prod`** — detect the repos where `dev` is ahead of `origin/production`, create a
   transient **release branch** `release/<YYYY-MM-DD>` from `origin/dev`, merge `origin/production`
   INTO it (conflicts resolved there, never on `dev`), run the release gate (`check-full`), push the
   branch to `origin/release/<YYYY-MM-DD>`, and tag the production checkpoint
   (`prod-checkpoint/<YYYY-MM-DD>`) on the pre-release `production` SHA.
2. **The user opens the PR** `release/<YYYY-MM-DD>` → `production` with the generated content. The
   release is not tied to a ticket and covers other teams' work too.
3. After the merge, sync `production` back into `dev` so the histories do not drift.

## Conflict resolution (CRITICAL)

Resolving a conflict MUST preserve OUR ticket's changes while keeping everything else from `dev`
intact:

- **Syncing with dev** (`origin/dev` → `<type>/<CODE>`): bring everything from `dev`, but NEVER lose
  what this ticket worked on/solved. Our change must survive the merge.
- Never discard one side blindly: understand both sides, combine them, then re-verify with
  `/check` in the affected repo(s).

## Who runs git

- By default, git mutations (`add` / `commit` / `reset` / `checkout`-to-discard / `push` /
  `pull`) are reserved for the user (see `quality-standards.md`).
- **Explicit exception**: when the user invokes `/ticket-create`, `/ticket-close`,
  `/git-commit`, `/git-sync-from-dev`, `/deploy-dev`, `/deploy-iop`, `/git-sync-repos`
  or `/git-cleanup`, the agent IS authorized to run the git operations
  those skills require — `/ticket-create`: `fetch` + `worktree add --no-track -b
  <type>/<CODE> origin/dev` (the branch is created IN the ticket worktree, never in the main repo);
  `/ticket-close`: `worktree remove` + `worktree prune`; `/git-commit`: `add` + `commit`
  (INSIDE the ticket worktree, using the generated message) **and, only when the user picks it in
  the form, `push` of the work branch**; `/git-sync-from-dev` / `/deploy-dev`:
  `fetch`, `merge`, `add` (resolved conflicts), the `--continue` and — in `/deploy-dev` only —
  `push <type>/<CODE>` → `origin/<type>/<CODE>` (+ `azure-pr.py` create+complete, merge to `dev`);
  `/deploy-iop`: `push <type>/<CODE>` (always,
  for repos with commits) and `push iop/<username>` (after merging the ticket into it; the deploy
  reads it from origin); `/deploy-iop-sync-from-dev`:
  `reset --hard` + `push --force-with-lease` of `iop/<username>` only; `/git-sync-repos`:
  `fetch` + fast-forward-only updates (`merge --ff-only`, `branch -f` after verifying ff);
  `/git-cleanup`: `fetch`, `branch -d/-D` (LOCAL only) — to complete the operation LOCALLY.
- The agent pushes ONLY the **work branch `<type>/<CODE>`** (via `/git-commit` option 3,
  `/deploy-dev` and `/deploy-iop`) and the **IOP branch `iop/<username>`** (via
  `/deploy-iop`, and via `/deploy-iop-sync-from-dev` with `--force-with-lease`). It **NEVER pushes
  `dev`/`production` or any other branch**. **Exception**: `/deploy-dev` MAY **create,
  approve and complete** the ticket PR (target `dev`, merge) via `.agents/scripts/azure-pr.py`,
  confirm-gated (`--yes`). The PR to `production`
  (release) stays the user's.

## Rules

- Always `git fetch origin` first; work against `origin/dev`, never a stale local ref.
- The work branch is created from `origin/dev`.
- **Work branches have NO upstream**: create them with `--no-track` so `git push` creates a NEW
  remote branch (never push to `origin/dev`); if one wrongly tracks `origin/dev`, UNSET it
  (`git branch --unset-upstream`).
- **NO cherry-pick.** `dev` receives only PRs of mergeable work.
- After resolving conflicts: re-run `/check` in the affected repo(s).
- The commit list lives in `.agents/tickets/<CODE>/commits.md` (per repo); it is maintained by
  `/git-commit`.
- Language and workspace outputs stay in English; never reference local paths outside the workspace
  in anything that leaves it.

## Azure DevOps authentication (local)

- Git over HTTPS to `dev.azure.com` authenticates with the PAT stored at `~/.config/azure/pat`
  through a host-scoped credential helper (`credential.https://dev.azure.com.helper`). The token
  is NEVER written to git config, logs, chat, PRs or comments.
- The remotes MUST NOT embed a credential: a stale embedded token makes `git push` fail with
  `Authentication failed` even when the PAT file is valid, because git never consults the helper.
- If a fetch/push fails with `Authentication failed`, run
  `python3 .agents/scripts/azure-git-auth.py` (idempotent: installs the helper, strips any embedded
  credential from the project remotes and tests `ls-remote`), then retry. `azure-pr.py` reads the
  same PAT file for the REST API.
