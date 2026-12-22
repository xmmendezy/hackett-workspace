---
name: deploy-dev
description: Sends a ticket to dev — auto-generates docs (ticket-write-docs) if missing, git-sync-from-dev, check-full, pushes the work branch, creates and completes the PRs sequentially (priority aix-ai-api -> app-api -> web-ui), publishes a ClickUp comment (no URLs) and sets the status to "deployed to dev". Never touches production. Per repo, only for repos WITH commits.
argument-hint: "[CODE] [plan-only]"
disable-model-invocation: true
---

# deploy-dev — send the ticket to `dev`

Ticket resolved at load: !`python3 .agents/scripts/ticket-session.py get 2>/dev/null`
Today (re-check with `date +%Y-%m-%d` if in doubt): !`date +%Y-%m-%d`
Arguments: $ARGUMENTS

Sends the ticket to **`dev`** end-to-end, per repo, **sequentially** and in this fixed **priority order**:
`aix-ai-api` → `app-api` → `web-ui` (a repo with no commits/worktree is skipped and the next one is processed).

1. **DOCS GATE** — if `docs.md` is missing, run `ticket-write-docs` (chained); then continue.
2. **SYNC** — merge `origin/dev` INTO the work branch `<type>/<CODE>` (as `git-sync-from-dev`), resolving conflicts.
3. **RELEASE GATE** — run `check-full` (the pre-PR build gate).
4. **PUSH** — push the work branch to `origin/<type>/<CODE>` (create it if missing).
5. **PR CONTENT** — generate it from the template (target `dev`).
6. **CREATE + COMPLETE THE PR** — via `python3 .agents/scripts/azure-pr.py` (merge to `dev`).
7. **CLICKUP COMMENT + STATUS** — publish the comment (PRs merged, ~15 min while deployments finish; NO URLs) and set
   the status to `deployed to dev`.
8. **REPORT**.

> **🚩 SCOPE — no IOP here.** This skill never touches the IOP branches and never asks about merging `origin/dev` into
> them: that question belongs ONLY to `/deploy-iop`. The sync merges `origin/dev` into the **work branch** `<type>/<CODE>`.

> **`dev` is the ticket's final step.** `production` is NEVER touched here: it is reached only through a product-wide
> **release** (`/deploy-prod`, branch `release/<YYYY-MM-DD>`).

> **🌐 LANGUAGE: ALL generated content MUST be in ENGLISH.** NEVER Spanish in outputs (the chat follows the user's language).

Rules that always apply:
- **PROHIBITED (always)**: NEVER touch `production`. NEVER force-push. NEVER touch the main repo checkout. NEVER write
  the PAT anywhere (it lives ONLY in `~/.config/azure/pat` or `AZURE_DEVOPS_EXT_PAT`; never in chat, git, logs, PRs or
  comments). **NEVER attempt to approve** (Azure DevOps rejects approving your own PR, and `dev` has no reviewer
  policy, so approval is not required).
- **AUTHORIZED (only inside this skill)**: `fetch`, `merge`, `add`, `--continue`, `check-full`, **`push` of the work
  branch `<type>/<CODE>`**, and **`azure-pr.py` create+complete** of the PR to `dev` (confirm-gated with `--yes`).
  Documented exception — see `.agents/rules/git-branches.md`.
- **Ticket documents live in the knowledge DB**: read/write them ONLY with
  `python3 .agents/scripts/kdb.py get|put|rev|ls|sync-run <CODE> …` through temp files in `/tmp`; never Read/Edit
  `.agents/tickets/**/*.md`.
- **Heavy commands** (check-full): orchestrator only, ONE at a time, wrapped in `python3 .agents/scripts/safe-run.py`
  (see the `check-full` skill). Sub-agents never run them. `VERDICT … EXIT=137/134` = killed = failure: STOP.
- **Anti-Freeze**: run the commands synchronously. No background/polling with waits >10s.
- A dismissed/skipped `AskUserQuestion` = STOP. Never guess.
- **`plan-only`** in `$ARGUMENTS`: do §1–§3 reading only (ticket, `docs.md` revision, commit set, worktrees and their
  branches) and report in the user's language which repos would be sent and in what order; no question, no sync, no gate, no push,
  no PR, no comment, no status. Stop there.

**📌 PREREQUISITES — the ONLY reasons a repo is SKIPPED/BLOCKED** (never skip a repo for any other reason):
1. **≥1 commit** — read the commit set from `commits.md` (a repo with `- No commits` is **SKIPPED** — there is nothing
   to send). If a later iteration adds commits in another repo, re-run and it is included.
2. **Worktree exists** at `.agents/tickets/<CODE>/code/<repo>/` (missing → the ticket has no worktree for that repo: it is
   not part of this ticket — leave it out; if it should be, `/ticket-add-project` adds it).
3. **Branch guard**: the worktree is on `<type>/<CODE>` (anything else → **ABORT**).
4. **Documentation gate**: `docs.md` — **auto-generated** via `ticket-write-docs` if missing (if it fails or the
   document is still missing → **ABORT**).

---

> **FAKE ticket guard.** If `python3 .agents/scripts/kdb.py state <CODE>` prints `fake`: do everything EXCEPT the ClickUp parts —
> skip §5 (the comment chain and its `clickup-cli` verification) and §6 (the status). Say so in the report (§7).

## 1. Determine the ticket (session memory first)

- Use the ticket printed above and state `Adopted ticket: <CODE>` — do NOT ask. If empty, use `Adopted ticket:` from
  the session context.
- If neither is available, the session does not know the ticket: ask with `AskUserQuestion` (suggest the existing
  tickets from `python3 .agents/scripts/kdb.py list --location open`; free text via "Other"); require confirmation and
  **wait for the answer — do NOT proceed until the ticket is explicitly confirmed**. Never call
  `ticket-session.py set`; keep the ticket in the conversation.
- A `<CODE>` in `$ARGUMENTS` that differs from the bound ticket → STOP: tell the user to open it with `aix <CODE>`.
- `python3 .agents/scripts/kdb.py ensure <CODE>` must succeed (else ABORT: `/ticket-create` first).
- Determine `<type>` (`fix` | `feat`) from the worktree branch name `<type>/<CODE>`.

## 2. Documentation gate (MANDATORY — auto-generate if missing)

Before sending to `dev`, the ticket MUST be documented:

```bash
python3 .agents/scripts/kdb.py rev <CODE> docs.md
```

- `0` (missing) → **run `ticket-write-docs` NOW** by following `.claude/skills/ticket-write-docs/SKILL.md` (chained: `Read` that SKILL.md and execute its steps inline in THIS turn — never via the `Skill` tool, never ask the user to type it) on the same ticket — it reads the
  ticket/plan/comments and writes `docs.md`, then re-check the revision.
- **`ticket-write-docs` fails/aborts, or `docs.md` is still missing after it → ABORT** (never send to `dev` without
  docs).
- **Already exists (≥ 1) → skip** `ticket-write-docs` (do NOT regenerate) and proceed.

## 3. Repos WITH commits (fixed priority order)

- Read the commit set: `python3 .agents/scripts/kdb.py get <CODE> commits.md`; keep ONLY repos with ≥1 commit.
- Iterate the fixed order **`aix-ai-api` → `app-api` → `web-ui`**; SKIP a repo with no commits or no worktree, and
  continue with the next one.
- If NO repo has commits → **ABORT** (run `/git-commit` first — nothing to send).

## 4. Per repo (SEQUENTIAL — finish one fully before starting the next)

For EACH repo in the priority order, run steps 4a–4e. **Do not parallelize** (heavy commands and deployments are
serialized; see `.agents/rules/execution-limits.md`). `WT=.agents/tickets/<CODE>/code/<repo>`.

### 4a. SYNC — follow `.claude/skills/git-sync-from-dev/SKILL.md`

(Chained: `Read` that SKILL.md and execute it inline in this turn — never via the `Skill` tool, never ask the user to type it.)

- **Branch guard**: the worktree MUST be on `<type>/<CODE>` (else ABORT):
  `git -C WT rev-parse --abbrev-ref HEAD`.
- `git -C <repo> fetch origin` (`<repo>` = the main checkout at the workspace root; on `Authentication failed` run
  `python3 .agents/scripts/azure-git-auth.py` and retry once); merge `origin/dev` INTO the work branch inside the
  worktree (`git -C WT merge origin/dev`), resolving conflicts to preserve the ticket's work (`add` the resolved files,
  `merge --continue`).
- Scoped verification.

### 4b. RELEASE GATE — `check-full` (includes the app startup smoke)

Follow `.claude/skills/check-full/SKILL.md` inside the ticket's worktree — the fast `check` gate, the production build,
AND the **app startup smoke** (`app-smoke.py`): build OK ≠ app starts. Heavy commands run through
`python3 .agents/scripts/safe-run.py --cwd .agents/tickets/<CODE>/code/<repo>` (serialized). `SMOKE=FAIL` blocks;
`SMOKE=EXTERNAL` (infra/env) is reported but does not block. Pre-existing errors: ignore unless they affect our work
or prevent startup (see the `check-full` skill).

### 4c. PUSH the work branch

```bash
git -C .agents/tickets/<CODE>/code/<repo> push -u origin <type>/<CODE>
```

- Pushes `local/<type>/<CODE>` → `origin/<type>/<CODE>`. NEVER push to `origin/dev`.
- If the push fails with `Authentication failed` (Azure DevOps), run `python3 .agents/scripts/azure-git-auth.py` (installs
  the PAT-backed credential helper and strips a stale embedded credential — see `.agents/rules/git-branches.md`) and
  retry once.

### 4d. PR CONTENT

Generate the PR content from `.agents/templates/pr.md` (target `dev`), **≤ 4000 characters**. Store it as the document
`pr/<YYYY-MM-DD>-<repo>.md` of the ticket (with `<YYYY-MM-DD>` = today; on a re-run the same name is rewritten as a
new revision):

```bash
N=$(python3 .agents/scripts/kdb.py rev <CODE> pr/<YYYY-MM-DD>-<repo>.md)   # 0 when it does not exist yet
python3 .agents/scripts/kdb.py put <CODE> pr/<YYYY-MM-DD>-<repo>.md --file /tmp/aix-pr-<CODE>-<repo>.md --base-rev $N --note "deploy-dev"
```

(exit 6 = CONFLICT → re-read the revision and retry). The **PR title** is the last commit subject:
`git -C WT log -1 --format=%s`. Keep `/tmp/aix-pr-<CODE>-<repo>.md` as the body file for 4e.

### 4e. CREATE + COMPLETE the PR (merge to `dev`)

```bash
python3 .agents/scripts/azure-pr.py \
  --repo <repo> \
  --source <type>/<CODE> \
  --target dev \
  --title "$(git -C .agents/tickets/<CODE>/code/<repo> log -1 --format=%s)" \
  --body-file /tmp/aix-pr-<CODE>-<repo>.md \
  --no-approve --complete --yes
```

- The script resolves the PAT from `~/.config/azure/pat` (or `AZURE_DEVOPS_EXT_PAT`). If it is missing/expired it stops
  with a clear message — ask the user to store it **locally** (NEVER paste it in chat). The token is never printed,
  logged, or committed.
- It creates the PR (idempotent: reuses an existing active PR) and **completes it (merge to `dev`)**.
- **Do NOT approve**: Azure DevOps rejects approving your own PR (the PAT is the creator), and `dev` has no reviewer
  policy, so approval is not required. `--no-approve --complete` is the correct combination.
- It prints a JSON line: `{"repo","prId","url","approved","completed"}`. Collect `url` and `completed`. If `completed`
  is false, STOP that repo and report (the merge is the user's then).
- If the create fails, **STOP that repo** and report.

### 4f. Next repo

After 4a–4e finish for the current repo, continue with the NEXT repo in the priority order.

## 5. ClickUp comment (chained — ALWAYS, and PUBLISHED)

After ALL repos are processed, CHAIN the `ticket-write-comment` skill (follow `.claude/skills/ticket-write-comment/SKILL.md`)
on the SAME ticket (already resolved — do NOT re-ask it) to GENERATE the comment. **Run it inline in THIS turn**: `Read` that SKILL.md and execute its steps yourself — NEVER via the `Skill` tool, and NEVER stop to tell the user to type it (see CLAUDE.md §5, "Chained skills").

- Pre-answer the **stage** as `verification` (the PRs are merged and deployments are finishing).
- Pre-answer the environment as `dev`; **do NOT ask the URL question** and **NEVER mention IOP**.
- **Context/goal**: the PRs were created and merged to `dev`; the work will be available in **~15 minutes** while the
  deployment pipelines finish.
- **Technical detail**: High-level — **NO PR URLs**, no branch names, no pipeline ids, no jargon.
- **Testing info**: Information only — no testing steps.
- Voice: first-person singular. Mentions: default (`@Juan Cetrangolo @Kevin Gonzalez`).
- `ticket-write-comment` MUST save the comment document AND its `## Work log` reference; **verify** with
  `python3 .agents/scripts/kdb.py get <CODE> ticket.md | grep -F "<saved-name>.md"`.
- Run `ticket-write-comment` through its LAST step, §8 (the publish-or-modify form): the comment is
  published to ClickUp there, with its own `sync-run … comment --yes`. This skill does not publish it a second time.

**PUBLISHED (MANDATORY)** — the chain ends with the comment posted to ClickUp:

- Confirm `COMMENTED <CODE>`.
- **VERIFY (MANDATORY)**: re-read and confirm the markdown is rendered (the posted text must NOT contain literal `**`):
  `clickup-cli comment list --task <CODE> --output json | jq -r '.[0].comment[]? | .text // ""' | grep -c '\*\*'`
  must print `0`.

## 6. Set the ClickUp status to DEPLOYED TO DEV

After the comment is published, set the status:

```bash
python3 .agents/scripts/kdb.py sync-run <CODE> set-status "deployed to dev" --yes
```

- This writes ClickUp (`--status "deployed to dev"`) and the stored ticket's `Status` field (mapped to `done`). If it
  fails, report it but continue.

## 7. Report (in the user's language)

- Per repo (priority order): synced with `dev`, `check-full` result, `origin/<type>/<CODE>` pushed, PR `#id` + URL,
  **completed (merged)**.
- The ClickUp comment name and confirmation it was **published**.
- The status change to `deployed to dev`.
- Remind the user: `dev` is the ticket's final step; promoting `dev` → `production` is a separate, product-wide step
  (`/deploy-prod`).

# IMPORTANT
- Run inside the workspace root (`.agents/` lives there).
- **Ticket memory first**: the ticket printed at load comes BEFORE asking; the form is only the fallback.
- **Documentation gate (MANDATORY)**: if `docs.md` is missing, RUN `ticket-write-docs` first (chained), then continue;
  ABORT if it fails or the document is still missing.
- **SEQUENTIAL + PRIORITY**: `aix-ai-api` → `app-api` → `web-ui`; skip repos without commits/worktree and continue
  with the next.
- **Creates + COMPLETES** the PRs (merge to `dev`); **NEVER approves** (self-approval is rejected and `dev` has no
  reviewer policy). If completion fails, STOP and report.
- **PUBLISHES** the ClickUp comment (~15 min, no URLs, no technical detail) and sets the status to `deployed to dev`
  (the publish is NOT optional).
- **Pushes ONLY the work branch `<type>/<CODE>`** — NEVER `dev` or `production`; NEVER force-push.
- **PAT**: only `~/.config/azure/pat` or `AZURE_DEVOPS_EXT_PAT`; never in chat/git/logs/PRs/comments.
- Branch/worktree model: see `.agents/rules/git-branches.md`.
- **Anti-Freeze**: run the commands synchronously. No background/polling with waits >10s; heavy commands via
  `safe-run.py`, one at a time.
