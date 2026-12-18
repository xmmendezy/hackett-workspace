<!--
  TEMPLATE for a new skill. Copy to .claude/skills/<name>/SKILL.md, delete these comments, fill in the <placeholders>.
-->
---
name: <skill-name>
description: <What it does + when to use it, one or two sentences. This text is always in context, keep it short.>
argument-hint: "<[optional args]>"        # remove if the skill takes no arguments
# model: claude-opus-5-5                  # ONLY if a specific model is wanted. FULL model IDs only (aliases may resolve
#                                         # to blocked/old models). Applies to the turn the user invokes with
#                                         # /<name>; an explicit CLI --model overrides it.
# effort: high
# context: fork                           # only for self-contained, non-interactive, heavy-context work;
# agent: general-purpose                  # the fork does not see the conversation and has no question tool
# background: false
# disable-model-invocation: true          # REQUIRED for side effects: git add/commit/push, PRs, ClickUp
#                                         # writes, deployments, ticket closing
---

# <skill-name> — <one-line purpose>

Ticket resolved at load: !`python3 .agents/scripts/ticket-session.py get 2>/dev/null`
Arguments: $ARGUMENTS

Rules that always apply (copy the ones the skill needs):
- Ticket: use the one printed above; if empty use `Adopted ticket:` from the session context; if
  neither, ask the user with `AskUserQuestion`. Never guess, never touch another ticket.
- Chat with the user in the user's language (English by default; Spanish if they write Spanish); every file/commit/PR/comment you write in English.
- Heavy commands: one at a time, from the workspace root, in the wrapped form
  `python3 .agents/scripts/safe-run.py --cwd <dir> --timeout <s> -- <cmd>`; read the last line
  `VERDICT=OK EXIT=<n>` (`EXIT≠0` = failed; `LOCK_BUSY`/`TEMP_ABORT`/`MEM_ABORT`/`TIMEOUT` = stop and
  report). Compute shell variables in the SAME Bash call that uses them.
- Git mutations only if the skill explicitly authorizes them (see `.agents/rules/git-branches.md`).
- Questions to the user: `AskUserQuestion` (≤4 options; free text via "Other"); long lists in chat.
- Project lists come from `python3 .agents/scripts/workspace.py list --present`; never hard-code the repos.

## Steps
1. …
2. …

## Completion
Report the result (and, if relevant, what was NOT done and why).

<!--
  CHECKLIST
  1. Every command must pass `.agents/scripts/heavy-guard.py`: wrapped form for heavy commands, no heavy command mixed
     with others in one Bash call (replay each command block through the guard).
  2. No extra steps, questions, stops, forced models or sub-agents beyond what the skill is for; a change to an existing
     skill's behaviour is proposed to the user first. An opt-in `plan-only` argument is allowed.
  3. Test: `/<name> plan-only` in a ticket session, then the real run.
  4. After changing a skill, review it line by line against its previous version and run the independent audit in
     .agents/tests/fidelity-audit.md; fix what is confirmed.
-->
