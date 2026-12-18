---
name: workspace-add-project
description: Adds code projects to the workspace — the developer picks one, several or all from the list in workspace.json; each is cloned into the workspace root (never twice), its dev/production branches are prepared, its tool requirements are checked, and it is recorded in workspace.local.json. One failure never stops the others.
argument-hint: "[plan-only]"
disable-model-invocation: true
---

# workspace-add-project — clone the projects you will work on

Arguments: $ARGUMENTS

The projects that CAN be
added are the `repos` of `workspace.json` (open list: the first three are `web-ui`, `app-api`, `aix-ai-api`; a developer
may add 1, 3, 5…). Which ones are on this machine is decided by the filesystem and recorded in `workspace.local.json`
(both read through `python3 .agents/scripts/workspace.py`).

> **🌐 LANGUAGE**: chat, forms and reports follow the user's language (English by default). Anything you write to a
> file is in English.

**🚩 PROHIBITED (always)**
- NEVER clone a project that is already present (folder with `.git`), never overwrite or move a folder, never `git push`.
- NEVER ask for, print or store the Azure PAT or any password (the PAT lives only in `~/.config/azure/pat`, created by the
  user). Never put a token in `workspace.json`, a remote URL, or a command line.
- NEVER touch the code of a project; only clone, fetch, create the local `dev`/`production` branches, check out the base.
- NEVER install TOOLS here (node, pnpm, uv… is `workspace-setup`): tools are only CHECKED. The only install allowed is the
  project's own packages, and only through `workspace-setup-deps.py --workspace <name>`.
- Run commands synchronously, one `git clone` per Bash call.

**⚠️ AUTHORIZED GIT (only inside this skill)**: typing this skill authorizes `clone`, `fetch`, local `branch <b> origin/<b>` and
`checkout <base>` on the projects the user picks. Nothing else.

- **`plan-only`**: do §1–§2 (show what is present / available) and stop: no form, no clone.

---

## 1. Read the project list

Run `python3 .agents/scripts/workspace.py list` and read the JSON. Each project has a `state`:
`present` (recorded, folder + `.git`), `unregistered` (folder + `.git`, not recorded — e.g. cloned by hand),
`missing` (recorded but the folder is gone), `available` (not on this machine).

- `unregistered` → register it now (`python3 .agents/scripts/workspace.py register <name>`) and report it as
  "already present (now recorded)". It is NEVER cloned.
- `present` → "already present", never cloned.
- Candidates to add = `available` + `missing`.
- If there are no candidates: say every project of the list is already in the workspace and stop.

## 2. Show the state

A short table: project | state | remote branch. With `plan-only`, stop here.

## 3. Ask which projects to add

`AskUserQuestion`, `multiSelect: true`, in the user's language. The FIRST option is "All" (all the candidates); then one
option per candidate (label = project name). A form allows 4 options: with more than 3 candidates, group them (e.g.
"All", "The first N", …) or list them in the chat and ask the user to answer with names. The user may pick none (→ stop
with "nothing added"). If "All" is selected together with names, treat it as All.

## 4. Process each chosen project, one at a time (a failure never stops the next)

For each project, in the order of `workspace.json`:

1. **Auth (once, before the first clone)**: `python3 .agents/scripts/azure-git-auth.py --helper-only`. Exit 3 (no PAT file)
   → every clone will fail for the same reason: explain that the PAT goes in `~/.config/azure/pat` (mode 600), created by
   the user and never pasted in the chat, mark all chosen projects "not cloned (no PAT)" and go to §6.
2. **Re-check right before cloning** (`workspace.py list`): if the folder now exists with `.git` → "already present".
   If the folder exists WITHOUT `.git` → "skipped: folder exists but is not a git repo (move it aside)"; do not touch it.
3. **Clone**: `git clone <remote> <path>` from the workspace root, using the `remote` and `path` of `workspace.json`.
   Failure (usually auth/network) → record the error, clean nothing else, continue with the next project.
   For a `missing` project whose folder is gone this is a normal clone.
4. **Branches** : ensure local `dev` and `production` exist
   (`git -C <path> show-ref --verify --quiet refs/heads/<b>` else `git -C <path> branch <b> origin/<b>`; if `origin/<b>`
   does not exist, say it and go on), then `git -C <path> checkout <branch>` (the project's base branch, default `dev`).
   `production` is never checked out.
5. **Make git use the PAT for this project**: `python3 .agents/scripts/azure-git-auth.py <name>` (strips any credential
   from the remote and verifies the access with a read-only `ls-remote`).
6. **Identity**: ensure the identity is saved (see "Identity" in the IMPORTANT section) and apply it to this project:
   `python3 .agents/scripts/workspace.py identity apply <name>` (local git config only; ticket worktrees share it).
7. **Requirements**: for each entry of the project's `requires` (node, pnpm, npm, uv, python…) check it is available
   (`command -v` / `--version`; `python` = the Python running the scripts, already guaranteed). A missing one is NOT
   installed here: record it as "needs <tool> — run `/workspace-setup`" (or the exact install route for that tool).
   If every required tool is present, install the project's own packages in its main checkout (one project per Bash
   call): `python3 .agents/scripts/workspace-setup-deps.py --workspace <name>` (pnpm / npm ci / uv by lockfile, through
   `safe-run.py`). If a tool is missing, skip the install and report "run `/workspace-setup`". A failed install is
   reported with its reason and never stops the next project.
8. **Record it**: `python3 .agents/scripts/workspace.py register <name>` (it also hides the folder from the workspace's
   git status through `.git/info/exclude`; the tracked `.gitignore` is never edited).

## 5. Verify

`python3 .agents/scripts/workspace.py list --present` — every project that was cloned must show as `present`.

## 6. Report (in the user's language)

Per project: cloned / already present / registered (was cloned by hand) / failed (with the reason and the next action) /
requirement missing (which). The next step: `/ticket-create` to start a ticket; if something failed for auth, what the user
must fix (PAT) and that re-running this skill only retries what is not present.

# IMPORTANT
- **Identity** (who the developer is: IOP username, git name and email): ONE source, the IOP MCP. Run
  `python3 .agents/scripts/workspace.py identity get`; if it answers `ok`, use it. If not (exit 4), load the tool
  (`ToolSearch` `select:mcp__iop__whoami`), call `mcp__iop__whoami` and save the answer:
  `python3 .agents/scripts/workspace.py identity set <username> <email> <name>`. If `whoami` fails (IOP not reachable /
  `/mcp` not authenticated), do NOT invent values and NEVER ask the user to type them: report "identity pending —
  authenticate `iop` with `/mcp` and re-run" and go on. The git identity is ALWAYS written to the LOCAL config of each
  repo (`python3 .agents/scripts/workspace.py identity apply [project]`, which uses `git config --local`); NEVER
  `git config --global` or `--system`, and never read the machine's global identity.
- The filesystem is the authority: `workspace.local.json` is memory. Never trust a recorded project without its folder.
- Idempotent: running it twice never clones twice.
- Per-project isolation: a failed project never aborts the others; the final report lists every failure.
- Anti-Freeze: synchronous commands only; a clone may take minutes — give that Bash call `timeout: 600000`.
