---
name: deploy-iop-sync-from-dev
description: Puts the per-user IOP integration branches (iop/<username>) back in order — either RESET them to origin/dev (cleanup / after a bad state) or ROLL BACK to the last viable point when a deploy fails, keeping the project repos in step (a repo must not keep a commit that another repo's rollback drops). Then redeploys the branches.
argument-hint: "[plan-only]"
disable-model-invocation: true
---

# deploy-iop-sync-from-dev — reset / roll back the IOP branches

Arguments: $ARGUMENTS

The IOP branches (`iop/<username>`) have **their own history** (they accumulate the tickets merged into the sandbox).
This skill puts them back in order. It is used at special moments:

- **RESET** — the IOP branches drifted, or a branch cleanup is wanted: reset them to `origin/dev`.
- **ROLLBACK** — a deploy failed and we must return to the **last viable point**, keeping the project repos **in step**.

After the reset/rollback it **deploys** the branches again. See `.agents/rules/deployment-iop.md`.

> **One environment per user** → the present project repos must always be deployed as a consistent set.

> **🌐 LANGUAGE: ALL generated content MUST be in ENGLISH** (the chat follows the user's language).

**🚩 PROHIBITED (always)**: NEVER touch `dev`/`production` or another user's branch. NEVER force-push any branch except
`iop/<username>`. NEVER deploy to `production`. NEVER run DB migrations by hand.

**⚠️ AUTHORIZED GIT (only inside this skill)**: `fetch`, transient `worktree add/remove/prune`, `merge`, `reset --hard`
and **`push --force-with-lease` of `iop/<username>` only**.

- **IOP MCP tools** are deferred: load them first with `ToolSearch`
  (`select:mcp__iop__whoami,mcp__iop__gates_check,mcp__iop__env_deploy,mcp__iop__deployment_wait,mcp__iop__env_status,mcp__iop__env_get`).
- **Heavy commands**: none here. **Anti-Freeze**: run the commands synchronously (see IMPORTANT).
- **`plan-only`** in `$ARGUMENTS`: do §2 reading only (`env.json`, fetch, the SHAs of `iop/<username>` and `origin/dev`
  per repo) and report in the user's language what each mode would do; no question, no reset, no push, no MCP call. Stop there.

---

## 1. Determine the mode (form)

Ask with `AskUserQuestion`:

> **What do we do with the IOP branches?**
> - **Reset to `origin/dev`** — discard the IOP history and start clean (recommended after branch cleanups or a
>   corrupted state).
> - **Roll back to the last viable point** — a deploy failed; go back to the last READY deployment.

Keep the answer.

## 2. Read the current state

> **IOP check (MANDATORY — before the first network op)**: call `mcp__iop__whoami`. It answers → IOP is reachable,
> continue. It fails or the `iop` MCP is unavailable → **STOP** and report it (the VPN is always up in a Claude
> session, so a failure is an IOP/MCP problem, not something to fix here).

- `.agents/iop/env.json` → product (`aix`), profile (`core`), env, `env_id`, `hosts`, `pins`, `last_ready` (deployment
  id + refs + shas).
- For each present project (`python3 .agents/scripts/workspace.py list --present`): `git -C <repo> fetch origin` (on
  `Authentication failed` run `python3 .agents/scripts/azure-git-auth.py` and retry once), then record `iop/<username>`
  (local + `origin/iop/<username>`) and `origin/dev`.

## 3. RESET — set every IOP branch to `origin/dev`

For EACH present project, with a **transient worktree** at `.agents/iop/code/<repo>` (`<username>` from
`.agents/iop/env.json` → `branches`; set shell variables in the same Bash call that uses them):

1. Attach the worktree to `iop/<username>` (create the branch from `origin/dev` if missing):
   `git -C <repo> worktree add "$PWD/.agents/iop/code/<repo>" iop/<username>`.
2. **Branch guard**: HEAD must be `iop/<username>` (`git -C "$WT" rev-parse --abbrev-ref HEAD`).
3. `git -C "$WT" reset --hard origin/dev` (the IOP history is intentionally discarded — say so).
4. `git -C "$WT" push --force-with-lease origin iop/<username>`.
5. Remove the transient worktree: `git -C <repo> worktree remove "$PWD/.agents/iop/code/<repo>"` and
   `git -C <repo> worktree prune`.

Then continue to §6 (deploy).

## 4. ROLLBACK — back to the last viable point, keeping the repos in step

1. **Target** — `env.json` → `last_ready`:
   - **Known** → for each of our repos, `git -C "$WT" reset --hard <last_ready.shas[repo]>` (that is the exact set that
     was READY together — the safest "in step" point).
   - **Unknown** (no `last_ready`) → fall back to `HEAD~1` per repo and **say so**.
2. **Which repo(s)?**
   - If the failing repo is ours, roll **that** repo back.
   - **Review the others**: a repo that "works" may depend on the commit being removed. For each repo, in its transient
     worktree (attached to `iop/<username>` as in §3 steps 1–2), first check that `<target>` is an ancestor of `HEAD`
     (`git merge-base --is-ancestor <target> HEAD`); if it is NOT (the branch was reset/rewritten since), say so —
     there is no clean "dropped" list for that repo. Otherwise show the commits that would be dropped:
     `git log --format='%h %s (%an, %ad)' --date=short <target>..HEAD`, with the ticket codes found in the subjects
     (`[A-Z]{2,6}-[0-9]+`) summarized per repo. Then ask with `AskUserQuestion` **which other repos to roll back too**
     (put those per-repo lists in the `question` field), so a repo is not kept with a commit another repo depends on.
   - Keep the final set **consistent** — never leave a repo ahead with a dependency that another repo just dropped.
3. Push each rolled-back branch with `--force-with-lease` (only `iop/<username>`), remove the transient worktrees.
4. Note: `pins` in `env.json` (e.g. `web-ui`) stay pinned — their target is the pinned ref, not `origin/dev`.

## 5. `pins` are respected

Repos in `env.json` → `pins` are **not** moved to `origin/dev` by a RESET, and not moved by a ROLLBACK beyond their
pinned ref. Report each one that was kept pinned and why.

## 6. Pre-flight + deploy

```
mcp__iop__gates_check(product="aix", profile="core", refs={...})   # our 3 on iop/<username>, rest on dev
mcp__iop__env_deploy(product="aix", profile="core", refs={...})
mcp__iop__deployment_wait(deployment_id=<id>, timeout_seconds=300)
mcp__iop__env_status(env="aix"); mcp__iop__env_get(env="aix")
```

- **Blocked** → do NOT deploy; report the message (an un-mapped dependency needs the platform fix — see
  `.agents/rules/deployment-iop.md`).
- **READY** → update `.agents/iop/env.json` (`hosts`, `last_ready`).

## 7. Report (in the user's language)

- Mode used (RESET / ROLLBACK) and the per-repo before → after SHAs.
- Which repos were rolled back and why (dependency review), and which stayed pinned.
- Deployment id, final state, URLs.
- Reminder: the IOP branches are shared across tickets — this skill is the ONLY one allowed to reset/force-push them.

# IMPORTANT
- Run inside the workspace root (`.agents/` lives there).
- **FORCE-PUSH ONLY `iop/<username>`** (`--force-with-lease`) — never `dev`, `production` or another branch.
- **RESET discards the IOP history on purpose** — state it before doing it.
- **ROLLBACK is a set**: prefer `last_ready.shas` (the exact combination that was READY); review the other repos before
  dropping commits.
- **Pins are respected** (`.agents/iop/env.json` → `pins`).
- **Transient worktrees only**; never switch the main repo checkout.
- Redeploy after the reset/rollback — a git change alone does not reach the environment.
- **Anti-Freeze**: run the commands synchronously. No background/polling with waits >10s.
