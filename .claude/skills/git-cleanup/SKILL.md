---
name: git-cleanup
description: Deletes LOCAL branches of closed/inactive tickets and ticketless branches across the selected repos — after fetching, verifying each candidate is fully pushed (contained in a remote branch), and explicit user confirmation. Never deletes remote branches.
argument-hint: "[plan-only]"
disable-model-invocation: true
---

# git-cleanup — delete stale local branches

Arguments: $ARGUMENTS

Deletes LOCAL branches that belong to closed/inactive tickets or to no ticket at all, across the selected repos (all
or the ones the developer picks, §0). For each repo it fetches, lists the candidate local branches, VERIFIES each candidate is fully
pushed (its local HEAD is contained in a remote branch), shows the full list, and deletes ONLY after explicit user
confirmation. Branches with unpushed commits (or not contained in any remote branch) are marked `KEEP` and never
deleted.

This skill is **disposable**: it exists only to clean up the current workspace and can be deleted once the branch list
is tidy.

> **🌐 LANGUAGE: ALL generated content MUST be in ENGLISH** (the chat follows the user's language).

**🚩 PROHIBITED (always)**: NEVER `git push`. NEVER delete a REMOTE branch. NEVER run heavy commands
(tests/builds/tsc).

**⚠️ AUTHORIZED GIT (only inside this skill)**: when the user explicitly invokes this skill, the agent MAY run `fetch`
and LOCAL `branch -d` / `branch -D`. This is the documented exception in `.agents/rules/git-branches.md`. Nothing else.

- **`plan-only`** in `$ARGUMENTS`: do §1–§4 and show the §5 table in the user's language; ask nothing and delete nothing.

---

## 0. Which repos

`python3 .agents/scripts/workspace.py list --present` (only projects on this machine). One project → use it, no question.
Several → `AskUserQuestion` (user's language, `multiSelect: true`): FIRST option "All", then one per project (more than 3:
group them or ask in the chat). A name in `$ARGUMENTS` (other than `plan-only`) selects that project with no question.
`plan-only` asks nothing: it covers all.

## 1. Fetch every repo

For EACH selected repo:
```bash
git -C <repo> fetch origin
```
(on `Authentication failed` run `python3 .agents/scripts/azure-git-auth.py` and retry once).

## 2. Determine the protected branches

- **Base branches** (never candidates): `dev`, `production`.
- **Active tickets** = the folders directly under `.agents/tickets/<CODE>/` (NOT under `closed/`):
  ```bash
  ls -d .agents/tickets/*/ | grep -v '/closed/'
  ```- For each active ticket `<CODE>`, its work branch `<TYPE>/<CODE>` (`<TYPE>` = `fix` | `feat`) is PROTECTED and never a
  candidate.
- **`iop/*`** (the per-user IOP integration branches, e.g. `iop/<username>`) are PROTECTED and never candidates.

## 3. List candidate branches (per repo)

For EACH repo, list LOCAL branches and keep as candidates every branch that is:
- NOT `dev` / `production`, AND
- NOT an active ticket's `<TYPE>/<CODE>`, AND
- NOT an `iop/*` branch (the per-user IOP integration branches are kept).

```bash
git -C <repo> branch --format='%(refname:short)'
```

Candidates typically include: branches of CLOSED tickets (`.agents/tickets/closed/<CODE>/`), old `<TYPE>/<CODE>-dev`
branches (the old model — no longer created), and ticketless branches (no matching ticket folder).

## 4. Verify each candidate is FULLY pushed (MANDATORY)

For EACH candidate branch, verify its local HEAD is contained in a remote branch — i.e. EVERY local commit is already on
`origin/*`. A name match is NOT enough: a local branch can exist on the remote by name yet still have unpushed commits.

```bash
git -C <repo> fetch origin                 # refresh origin/* first
sha=$(git -C <repo> rev-parse <branch>)
git -C <repo> branch -r --contains "$sha"  # non-empty => fully pushed
```

- **Fully pushed (contained in a remote branch)** → eligible for deletion (still requires confirmation in §5).
- **Has unpushed commits (not contained)** → mark `KEEP (unpushed commits)` and NEVER delete it (deleting would lose
  local work).
- `git -C <repo> ls-remote --heads origin <branch>` (name existence only) is NOT sufficient and must not be used as the
  sole check.

## 5. Show the full list and confirm

- Present, per repo, a table: branch | ticket (or "ticketless") | fully pushed? | action (`DELETE` /
  `KEEP (unpushed commits)`).
- Ask the user for explicit confirmation with `AskUserQuestion` (put the table in the `question` field; if the form
  cannot render, ask in plain chat and wait for a typed answer).
- **Delete ONLY after explicit confirmation. If the user dismisses or skips it: STOP — delete nothing.**

## 6. Delete LOCAL branches only

For EACH confirmed branch (verified fully-pushed in §4):
```bash
git -C <repo> branch -D <branch>   # force-delete is safe here: §4 proved all commits are on the remote
```

- **LOCAL only** — NEVER delete a remote branch (`git push origin --delete` is FORBIDDEN).
- Never delete a candidate that was marked `KEEP (unpushed commits)`.

## 7. Report (in the user's language)

- Per repo: branches deleted, branches kept (`KEEP (unpushed commits)`), branches skipped.
- Reminder: this skill is LOCAL only — it never pushes and never deletes remote branches.

# IMPORTANT
- Run inside the workspace root (`.agents/` lives there).
- **VERIFY BEFORE DELETE**: a candidate is deletable ONLY if it is FULLY pushed (its local HEAD is contained in a remote
  branch, §4); branches with unpushed commits are `KEEP (unpushed commits)` and are NEVER deleted. A name-only remote
  check is insufficient.
- **User confirmation is MANDATORY** before any deletion — show the full list first. If the user dismisses or skips the
  question, STOP and delete nothing.
- **LOCAL only**: `git -C <repo> branch -d` / `-D`. **NEVER delete a remote branch** and NEVER `git push`.
- **NEVER** touch `dev` / `production`, the active tickets' `<TYPE>/<CODE>`, or `iop/*`.
- **NEVER run heavy commands** (tests/builds/tsc).
- Branch model: see `.agents/rules/git-branches.md`.
- **Anti-Freeze**: run the commands synchronously. No background/polling with waits >10s.
