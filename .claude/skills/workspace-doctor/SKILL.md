---
name: workspace-doctor
description: Checks whether the workspace is ready to use — tools (Python, Node, clickup-cli, rtk, ffmpeg, jq, curl), credentials (ClickUp login, Azure PAT) and every added project — reports what is broken and, if the user chooses, repairs it (itself when it can, guiding the user when it cannot). Other skills read the same check (workspace.py doctor) to skip readiness questions.
argument-hint: "[--refresh] [plan-only]"
disable-model-invocation: true
---

# workspace-doctor — is the workspace ready?

Arguments: $ARGUMENTS

NEW skill. The check itself is a script (`python3 .agents/scripts/workspace.py doctor`, JSON, no LLM tokens, a few
hundred ms); this skill is the human face of it: it shows the result and offers the repair. Other skills call the SAME
script and only read `ok` / `problems` — they never ask readiness questions when `ok` is true.

> **🌐 LANGUAGE**: chat, forms and reports follow the user's language (English by default). Anything you write to a
> file is in English.

**🚩 PROHIBITED (always)**: everything `workspace-setup` prohibits — never ask for or pass a password through the chat, a
command line, an env var or a file; never `curl | sh`; never reinstall what is present; never create credentials for the
user; never `git push`; never touch the code of the projects.

## 1. Check

Run `python3 .agents/scripts/workspace.py doctor` (add `--refresh` if it is in `$ARGUMENTS`: it ignores the 24 h ClickUp
cache). It checks, and re-checks EVERY time (cheap): Python (≥ 3.9 + SQLite FTS5 trigram), Node, npm, clickup-cli, rtk,
ffmpeg, jq, curl, fnm, the Azure PAT file and its mode, and — for every project in the workspace — that it is really
there and that the tools in its `requires` are on PATH. Only the ClickUp login is cached (24 h, per OS).
It also writes `workspace.local.json`.

If the script cannot run at all (no usable Python: `python3`, `python`, `py -3` all fail), do not guess: say the workspace
is not ready and that `/workspace-setup` installs Python first (its phase 1 needs no script).

## 2. Report

A table: area | item | state. Then the `problems` list, grouped: **required** (the workspace cannot work) and **optional**
(`rtk`, `ffmpeg`, `jq`, `curl`, `fnm`; an unrecorded project; the developer identity). `ok: true` → "the workspace is ready" and stop (one line,
no questions). With `plan-only`, stop after the report.

## 3. Offer the repair (only when there are problems)

`AskUserQuestion`, one question, user's language, listing the problems in the question text; options: **Repair** /
**Do not repair** (the report stays as the result). If the user declines, stop.

## 4. Repair (only if the user chose it)

Per problem, by its `fix`:
- `install-python`, `install-node`, `install-clickup-cli`, `install-rtk`, `install-ffmpeg`, `install-jq`,
  `install-curl`, `install-fnm`, `install-pnpm`, `install-uv`, `path-hint`: read `.claude/skills/workspace-setup/SKILL.md`
  and follow ITS §4 (privileges without a shared password) and §5 (how to install that item, one per Bash call, per OS).
  Do only the items that are broken; do not run the rest of that skill.
- `register` (a project cloned by hand): `python3 .agents/scripts/workspace.py register <name>`.
- `add-project` (recorded, folder gone): tell the user to run `/workspace-add-project` (it clones again).
- `set-identity`: get the identity from the IOP MCP `whoami` (`ToolSearch` `select:mcp__iop__whoami`), save it with
  `python3 .agents/scripts/workspace.py identity set <username> <email> <name>` and apply it with
  `python3 .agents/scripts/workspace.py identity apply` (LOCAL git config of each project only; never `--global`).
  If `whoami` fails, tell the user to authenticate `iop` with `/mcp`.
- `chmod-pat`: `chmod 600 ~/.config/azure/pat` (POSIX).
- `user-clickup-setup`, `user-azure-pat`: only the user can do these (they involve their own token). Explain exactly what
  to do — `clickup-cli setup` in their own terminal; put the Azure PAT in `~/.config/azure/pat` (mode 600) — and that the
  token is never typed in this chat.

When something cannot be resolved (no native password dialog, network error, unsupported OS), stop THAT item, show the
error, give the exact manual route and ask the user to collaborate; continue with the rest.

## 5. Re-check and report

Run `python3 .agents/scripts/workspace.py doctor --refresh` again and show what was fixed and what remains, with the exact
next action for the user.

# IMPORTANT
- The doctor only skips READINESS checks in other skills. It never replaces a confirmation that protects an action
  (push, delete, deploy, force-push, ClickUp writes): those keep their original gates.
- A recorded project whose folder is gone is reported, never silently dropped from `workspace.local.json`.
- Installs: one item per Bash call (the heavy-guard hook denies mixed commands); global `-g` tool installs are allowed.
