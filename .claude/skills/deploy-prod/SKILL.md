---
name: deploy-prod
description: Promotes dev to production for the whole product — detects which repos have commits on dev that production lacks, creates a release/<YYYY-MM-DD> branch per repo (based on dev, with origin/production merged in), tags production as a checkpoint, pushes the branch + tag, generates the PR content (target production) and CREATES the PRs in Azure (create-only: never approves, never completes). Not tied to a ticket.
argument-hint: "[plan-only]"
disable-model-invocation: true
---

# deploy-prod — promote `dev` to `production`

Today (re-check in §0): !`date +%Y-%m-%d`
Arguments: $ARGUMENTS

Promotes the integration branch **`dev`** to **`production`**, repo by repo. This is a **release**, not a ticket: there
is NO session-ticket lookup and NO ticket worktree — the work happens in transient **release worktrees** at
`.agents/releases/<date>/code/<repo>/`. That folder holds ONLY the worktrees (git-ignored); every document of the release
(`ticket.md`, `comment.md`, `pr/<repo>.md`) lives in the DB under the record `REL-<YYYYMMDD>`.

1. **DETECT** — which repos have commits on `origin/dev` that `origin/production` lacks.
2. **BRANCH** — `release/<YYYY-MM-DD>` per repo, based on `origin/dev` (transient worktree).
3. **MERGE** — `origin/production` INTO the release branch, so production's history becomes an ancestor and the PR is a
   clean fast-forward. Conflicts are resolved HERE, never on `dev`.
4. **VERIFY** — dependencies + `check-full` per repo (the release gate).
5. **PUSH** — the release branch to `origin/release/<YYYY-MM-DD>`.
6. **TAG** — `prod-checkpoint/<YYYY-MM-DD>` on the `origin/production` SHA, pushed to origin.
7. **PR CONTENT** — generated per repo (target `production`).
8. **CREATE THE PR** — per repo via `azure-pr.py` in CREATE-ONLY mode (no approve, no complete); collect each PR URL.
9. **COMMENT** — chained `ticket-write-comment` in RELEASE MODE (no ticket) with the created PR URLs → saved to
   `comment.md` of the release record `REL-<YYYYMMDD>` in the DB.
10. **REPORT**.

> **🚩 SCOPE**: this is the ONLY skill that reads `production`. It merges FROM production, pushes a release branch + a
> checkpoint tag, and CREATES the release PRs in Azure (create-only) — it NEVER pushes `dev` or `production` itself and
> NEVER approves or completes the PRs.

> **🌐 LANGUAGE: ALL generated content MUST be in ENGLISH** (the chat follows the user's language).

**🚩 PROHIBITED (always)**: NEVER `git push origin dev` / `git push origin production`. NEVER merge the release branch
into `dev`/`production` locally. NEVER force-push. NEVER move or rewrite an existing tag. NEVER switch the main repo's
checkout. NEVER approve or complete the PR — the PRs are created in Azure (create-only) and the user reviews and merges
them.

**⚠️ AUTHORIZED (only inside this skill)**: `fetch`, `worktree add/remove`, `merge`, `tag -a`, `push` of the release
branch `release/<date>` and the checkpoint tag `prod-checkpoint/<date>`, and **`azure-pr.py` create-only** of the release
PRs to `production` (`--yes`; NEVER `--approve`, NEVER `--complete`). Documented exception — see
`.agents/rules/git-branches.md`.

**📌 PREREQUISITES**: `origin/dev` and `origin/production` must exist in the repo. A repo with NO commits on `dev` that
`production` lacks is **SKIPPED** (nothing to release). A repo where the merge conflicts cannot be resolved safely is
**ABORTED** (reported; the others continue).

**Heavy commands** (§5): one at a time through `python3 .agents/scripts/safe-run.py` (see `check-full`); sub-agents never run
them. `EXIT=137/134` = killed = STOP.

- **`plan-only`** in `$ARGUMENTS`: do §0–§1 only (date, fetch, ahead/behind per repo, ticket codes) and report in the user's language
  what the release would contain; no confirmation form, no worktree, no push, no tag, no PR.

---

## 0. Get the REAL date (MANDATORY — run this FIRST)

```bash
date +%Y-%m-%d
```

Record the output as `<YYYY-MM-DD>` and use it for the branch (`release/<YYYY-MM-DD>`), the tag
(`prod-checkpoint/<YYYY-MM-DD>`) and the folder (`.agents/releases/<YYYY-MM-DD>/`). NEVER reuse a date from earlier in
the session or from context.

If a release for that date already exists (the branch or the tag is already present), append an incrementing suffix to
ALL of them: `<YYYY-MM-DD>-2`, `<YYYY-MM-DD>-3`, … (a release is never overwritten).

**Release record (DB)**: the release's documents (PR texts, comment) live in the knowledge DB under the pseudo-ticket
`REL-<YYYYMMDD>` (the date without dashes; with a `-n` suffix in §0 append `n`: `2026-12-16-2` → `REL-202612162`). It is
created in §3 and archived at once, so it never shows as an open ticket. No release document is a real file.

## 1. Choose the repos, fetch and detect the payload (per repo)

**Which repos go in this release**: `python3 .agents/scripts/workspace.py list --present`. One project → use it, no
question. Several → `AskUserQuestion` (user's language, `multiSelect: true`): FIRST option "All", then one per project
(more than 3: group them or ask in the chat). A release may be a single repo. Only the chosen repos are fetched, tagged and
released; the rest of this skill's "every repo" means the chosen ones.

For each chosen repo:

```bash
git -C <repo> fetch origin --prune
```

(on `Authentication failed` run `python3 .agents/scripts/azure-git-auth.py` and retry once). For EACH repo compute:

```bash
ahead=$(git -C <repo> rev-list --count origin/production..origin/dev)   # payload: dev-only commits
behind=$(git -C <repo> rev-list --count origin/dev..origin/production)  # production-only commits (divergence)
```

- `ahead` = commits on `dev` that `production` lacks → **the release payload**.
- `behind` = commits on `production` that `dev` lacks → **divergence**. It is expected and harmless: the merge in §4
  brings those commits in. Report it as a WARNING (the histories drifted).
- A repo is **RELEASED** when `ahead > 0`. A repo with `ahead == 0` is **SKIPPED** (`nothing to release`).

If NO repo has `ahead > 0` → **ABORT** and report "nothing to promote: `dev` and `production` are identical in the
chosen repos".

Also collect the payload summary for the confirmation: per repo, the commit count and the ticket codes
(`git -C <repo> log --no-merges --format='%s' origin/production..origin/dev | grep -oE '[A-Z]{2,6}-[0-9]+' | sort -u`).

## 2. Confirm the release (ONE question round)

Show a single `AskUserQuestion` form with the detected plan and ask for confirmation (put the plan text in the
`question` field):

```
Release <YYYY-MM-DD>
  <repo> : <ahead> commits, <behind> production-only   -> release/<date>   (one line per chosen repo)
  tag        : prod-checkpoint/<date> (on each repo's origin/production)
```

Options: **Proceed** (recommended) / **Cancel**. If the user cancels → stop, change nothing.

A release pushes an immutable tag: NEVER skip this confirmation.

## 3. Create the release record and the release worktrees (per repo to release)

First the record (once per release; skip if `python3 .agents/scripts/kdb.py rev REL-<YYYYMMDD> ticket.md` is ≥ 1):

```bash
mkdir -p .agents/tickets/REL-<YYYYMMDD>
```

Write `.agents/tickets/REL-<YYYYMMDD>/ticket.md` as: `# Release <YYYY-MM-DD>`, then `## Fields` with `- **Code:**
REL-<YYYYMMDD>` and `- **Status:** release`, `## Summary` (`Release dev → production <YYYY-MM-DD>`) and an empty
`## Work log`. Then, one command per Bash call:

```bash
python3 .agents/scripts/kdb.py ensure REL-<YYYYMMDD> --type release
python3 .agents/scripts/kdb.py close REL-<YYYYMMDD>
```

The main repos are NEVER switched — the release lives in its own worktree:

```bash
git -C <repo> worktree add --no-track -b release/<date> "$PWD/.agents/releases/<date>/code/<repo>" origin/dev
```

- **Branch guard (MANDATORY)** — verify BEFORE mutating:
  ```bash
  git -C "$PWD/.agents/releases/<date>/code/<repo>" rev-parse --abbrev-ref HEAD   # MUST equal release/<date>
  ```
  Anything else → **ABORT** that repo.
- If the branch already exists locally → use the `<date>-n` suffix chosen in §0 (never reuse it).
- The release branch is based on **`origin/dev`** (the payload), not on production.

## 4. Merge production into the release branch (per repo)

```bash
git -C <wt> merge origin/production --no-edit -m "Merge origin/production into release/<date>"
```

- **No divergence** (`behind == 0`) → already up to date / fast-forward; nothing to resolve.
- **Diverged** → a real merge. Resolve conflicts so the release contains BOTH sides:
  - the payload from `dev` (never lose it), AND
  - every production hotfix (never drop one).
  Understand both sides before editing; when in doubt, keep both intents and adapt the code. Then
  `git -C <wt> add <paths>` + `git -C <wt> commit --no-edit` (or `merge --continue`).
- **Unresolvable conflict** → **ABORT** that repo: do NOT force the merge. Report the conflicting paths and continue
  with the other repos. If the user needs it, the repo can be retried later.
- Record the conflict list and the resolutions for the PR content (§8).

## 5. Verify (per repo — the release gate)

1. **Dependencies FIRST**, alone in its own Bash call (a fresh worktree has no `node_modules`/`.venv`; a missing install
   produces misleading failures):
   ```bash
   python3 .agents/scripts/workspace-setup-deps.py --dir .agents/releases/<date> <repo>
   ```
2. Run the `check-full` skill's steps (`.claude/skills/check-full/SKILL.md`: fast gate + production build + startup
   smoke) **inside the release worktree** `.agents/releases/<date>/code/<repo>` — it has no ticket, so use that path as
   `WT` wherever the skill says `.agents/tickets/<CODE>/code/<repo>`. **Always run the FULL gate (fast gate + production
   build + smoke) on every released repo** — never skip it because the worktree looks "unchanged" against `origin/dev`:
   a release carries tickets and work from several people (not only ours) that nobody has built together, and
   `origin/production` was just merged in. For the scoped fast gate, the changed files are the whole payload:
   `git -C "$WT" diff --name-only origin/production...HEAD` (not the diff against `origin/dev`, which is empty). Heavy commands are serialized through
   `safe-run.py` — one repo at a time, never in parallel (`.agents/rules/execution-limits.md`).

If the gate fails → fix it on the release branch (it is a release branch, not a ticket), re-run, and record the fix in
the PR content. If it cannot be fixed safely → ABORT that repo and report.

## 6. Push the release branch (per repo)

```bash
git -C <wt> push origin release/<date>
```

Creates `origin/release/<date>` (never pushes to `dev`/`production`). If the push fails with `Authentication failed`,
run `python3 .agents/scripts/azure-git-auth.py` and retry once (see `.agents/rules/git-branches.md`). Verify the remote
ref exists and points at the same SHA:

```bash
git -C <wt> ls-remote origin "refs/heads/release/<date>"
git -C <wt> rev-parse HEAD
```

## 7. Tag the production checkpoint (per repo)

The tag marks the **current `production` HEAD** — the point to roll back to if the release goes wrong:

```bash
sha=$(git -C <wt> rev-parse origin/production)
git -C <wt> tag -a "prod-checkpoint/<date>" -m "Production checkpoint before release <date>
repo: <repo>
commit: $sha
release branch: release/<date>" "$sha"
git -C <wt> push origin "prod-checkpoint/<date>"
```

- **Annotated** tag (`-a`), so it carries the repo, the SHA and the release branch.
- **Never move it**: if the tag already exists (locally or on origin) → use the `<date>-n` suffix from §0. A checkpoint
  is immutable.
- Verify the local tag points at the production SHA:
  ```bash
  git -C <wt> rev-parse "prod-checkpoint/<date>^{commit}"   # MUST equal $sha
  ```
- The SAME tag name in every released repo is intentional: it is one cross-repo checkpoint.

## 8. Generate the PR content and create the PR (per repo)

Analyze the release branch against production:

```bash
git -C <wt> log --no-merges --format='%h|%s' origin/production..HEAD
git -C <wt> log --merges --format='%s' origin/production..HEAD
git -C <wt> diff --stat origin/production...HEAD
```

Build the summary **intelligently** — a release can carry dozens of commits and other teams' work:

1. **Group by ticket code** (`[A-Z]{2,6}-[0-9]+` in the subject): count commits per ticket and list the tickets. When a
   code matches a local ticket, use its title: if the ticket is in the DB (`python3 .agents/scripts/kdb.py get <CODE>
   ticket.md` succeeds) use that; if it is not in the DB yet (exit 4), read `.agents/tickets/<CODE>/ticket.md` or
   `.agents/tickets/closed/<CODE>/ticket.md` (read-only; never run `ensure` just for a title). Otherwise use the commit
   subjects.
2. **Group by type** (`feat` / `fix` / `chore` / `docs` / `refactor` / `perf` / `test`) so the reader sees the shape of
   the release.
3. **Call out the risks**: production-only commits merged in (divergence), conflict resolutions, and anything that
   changes behavior in production.
4. **Do not paste raw commit lists** — summarize. The PR body is a release note, not a log.

Fill `.agents/templates/pr.md` (target **`production`**):
- **Title**: `chore(release): dev → production (<YYYY-MM-DD>)`
- **Type of Change**: release / promotion.
- **Summary**: payload size (commits, tickets), the grouped ticket list, the divergence note.
- **Changes**: bullets grouped by type/area.
- **How to Test**: regression was already covered on `dev` (and in IOP before the PR to `dev`); state the smoke-test
  areas for the released tickets.
- **Related Issue(s)**: ClickUp links `https://app.clickup.com/t/9015896416/<CODE>` for the tickets.
- **Pipeline Status**: the build definition link from the template.
- **Impact / Risks**: conflict resolutions, production-only commits, rollback tag (`prod-checkpoint/<date>`).

Write it to `/tmp/aix-pr-REL-<YYYYMMDD>-<repo>.md`, **≤ 4000 characters** (`wc -c`); if over, trim the lower-value
bullets first. Then store it in the release record:

```bash
N=$(python3 .agents/scripts/kdb.py rev REL-<YYYYMMDD> pr/<repo>.md)   # 0 when new
python3 .agents/scripts/kdb.py put REL-<YYYYMMDD> pr/<repo>.md --file /tmp/aix-pr-REL-<YYYYMMDD>-<repo>.md --base-rev $N --note "deploy-prod"
```

(exit 6 = CONFLICT → re-read and retry).

### 8.1 Create the PR (per repo — CREATE-ONLY)

```bash
python3 .agents/scripts/azure-pr.py \
  --repo <repo> \
  --source release/<date> \
  --target production \
  --title "chore(release): dev → production (<YYYY-MM-DD>)" \
  --body-file /tmp/aix-pr-REL-<YYYYMMDD>-<repo>.md \
  --no-approve --yes
```

- **CREATE-ONLY**: do NOT pass `--complete` (never merge) and do NOT pass `--approve` (Azure DevOps rejects
  self-approval). The user reviews and merges the PRs.
- The script is idempotent: it reuses an existing active PR for the same source/target.
- It prints a JSON line: collect the `url` for each repo (it goes into the release comment and the report). If creation
  fails for a repo, report it and continue with the others — never invent a URL.

## 9. Comment (chained — ALWAYS)

After the PR content is generated and the PRs are created, generate the release comment by CHAINING the
`ticket-write-comment` skill (`.claude/skills/ticket-write-comment/SKILL.md`) in **RELEASE MODE**. **Run it inline in THIS turn**: `Read` that SKILL.md and execute its steps yourself — NEVER via the `Skill` tool, and NEVER stop to tell the user to type it (see CLAUDE.md §5, "Chained skills"). (There is no ticket —
do NOT look up the session ticket, do NOT read any ticket history, do NOT append a work log):

- **Mode**: RELEASE MODE — the chained skill saves the comment as the DB document `comment.md` of the release record
  `REL-<YYYYMMDD>` (`kdb.py put`; a re-run is a new revision).
- **Stage label**: `**Verification of the Dev → Production merge**` — always explicit, never a bare `Verification`.
- **Context to pass** (from this run — never invent):
  - the release branch and its PRs target `production` (**ready for review, not approved yet**);
  - per repo: branch created from `dev`, payload size (commits), current `production` merged in, release-gate result,
    clean/conflict note;
  - the checkpoint tag `prod-checkpoint/<date>` (same name in all repos) and its technical reasons, in plain language;
  - the **real PR URL for each repo that got a PR** (created in §8.1 — never a placeholder, never invented);
  - the next step: once validated and approved, the PRs are merged into `production`.
- **No QA request** and **no IOP mention**: QA happens in IOP, before `dev`; the release already passed it.
- **VERIFY (MANDATORY)**: after saving, confirm the document exists and is within the size limit
  (`python3 .agents/scripts/kdb.py get REL-<YYYYMMDD> comment.md | wc -c`).

## 10. Report (in the user's language)

Per repo released: payload size, `check-full` result, `origin/release/<date>` pushed, tag `prod-checkpoint/<date>`
pushed, the stored PR document (`REL-<YYYYMMDD>/pr/<repo>.md`) and the **created PR URL**. Per repo skipped/aborted: the
reason. The release comment document (`REL-<YYYYMMDD>/comment.md`).

Remind the user:
- Review the created PRs `release/<date>` → `production` (URLs above) and merge them when approved.
- After the merge, production's checkpoint is `prod-checkpoint/<date>` (same name in every released repo): that is the
  rollback point.
- If production was ahead of dev (divergence), plan a follow-up sync of `production` into `dev` so the gap does not
  keep growing.

### Cleanup (only when the user asks)

The release worktrees stay until the PR is merged or abandoned. To remove them (run it yourself when asked):

```bash
git -C <repo> worktree remove --force "$PWD/.agents/releases/<date>/code/<repo>"
git -C <repo> worktree prune
```

The release record `REL-<YYYYMMDD>` stays in the DB (the PR content is the release record).

# IMPORTANT
- Run inside the workspace root (`.agents/` lives there).
- **NO ticket**: this skill never reads the session ticket and never touches ticket worktrees. It operates on the base
  repos and its own release worktrees; its documents live in the DB under `REL-<YYYYMMDD>`.
- **Only repos with `ahead > 0`** are released; the rest are skipped.
- **Branch guard** (`release/<date>`) is verified before any mutation.
- **Pushes ONLY** the release branch and the checkpoint tag — NEVER `dev`/`production`.
- **Tags are immutable**: never move or re-create an existing checkpoint tag.
- The PRs are CREATED in Azure (create-only: never approve, never complete); the user reviews and merges them into
  `production`.
- **ALWAYS end with the chained release comment** (§9): run `ticket-write-comment` in RELEASE MODE on the same release —
  it saves the DB document `comment.md` of `REL-<YYYYMMDD>` (no real ticket, no work log).
- Branch/worktree model: see `.agents/rules/git-branches.md`.
- **Anti-Freeze**: run the commands synchronously. No background/polling with waits >10s.
