---
name: workspace-setup
description: Prepares a fresh machine for this workspace — checks and installs what the workspace itself needs (Python 3 for the scripts, Node + npm and clickup-cli for ticket sync, optional helpers), safely and without ever asking for a password in the chat; when something cannot be done it tells the user exactly what to do. Ends by offering to add projects (workspace-add-project).
argument-hint: "[plan-only]"
disable-model-invocation: true
---

# workspace-setup — prepare this machine for the workspace

Arguments: $ARGUMENTS

This skill installs the machine's tools; cloning the code repos belongs to
`workspace-add-project`). It prepares the machine for the WORKSPACE repo only — never for the code projects (their
dependencies are handled by `workspace-add-project`). It is idempotent: safe to run again.

> **🌐 LANGUAGE**: chat, forms and reports follow the user's language (English by default). Anything you write to a
> file is in English.

**Already satisfied (never check, never install):** `git` and `claude` — the user needed both to reach this skill.

**🚩 PROHIBITED (always)**
- NEVER ask for, read, echo, store or pass a password/secret through the chat, a command line, an environment variable
  or a file. NEVER use `sudo -S`, `echo pw | sudo`, `expect`, or any trick that feeds a password to a command.
- NEVER install anything that is already present (search first, §2). NEVER remove or downgrade anything.
- NEVER `git push`, never touch the code projects, never create credentials for the user (ClickUp login, Azure PAT).
- NEVER run a script piped from the network (`curl … | sh`).
- Run installs one per Bash call (the heavy-guard hook denies mixed commands). Run commands synchronously.

- **`plan-only`** in `$ARGUMENTS`: do §1–§3 (detect + report what would be installed and how) and stop: no install, no form.

---

## 1. What this workspace needs

| Need | Why | Required |
|---|---|---|
| **Python ≥ 3.9** (standard library only; its SQLite must have FTS5 with the `trigram` tokenizer, i.e. SQLite ≥ 3.34) | every hook and script (`kdb.py`, `safe-run.py`, `aix.py`, …) | yes |
| **Node.js + npm** | `clickup-cli` runs on them | yes (ticket sync) |
| **clickup-cli** (npm package `@nick.bester/clickup-cli`) | ClickUp ↔ tickets (`kdb.py sync-run`) | yes (ticket sync) |
| `rtk` | compacts command output (the hook works without it) | installed too |
| `ffmpeg` | downsizes ticket images before analysis (the skill uses the original without it) | installed too |
| `jq`, `curl` | a few skills | installed too |

Credentials are CHECKED, never created (§6): ClickUp login (`clickup-cli setup`) and the Azure PAT (`~/.config/azure/pat`).

## 2. Detect (read-only; several independent commands may share one response)

**Two phases.** The doctor script needs Python, so:
- **Phase 1 — no script (you, the agent)**: find Python yourself. Try `python3`, `python`, `py -3` (and the usual places:
  Windows Store/`py` launcher, `C:\Python*`, Homebrew, `~/.pyenv`). Needs ≥ 3.9 with SQLite FTS5 trigram. If none works,
  install it (§4–§5). Whatever command finally works is the PYTHON COMMAND of this machine: save it with
  `<that command> .agents/scripts/workspace.py note python-command "<command>"` (e.g. `python`, `py -3`) and use it for
  every script from then on (the docs say `python3`; substitute it).
- **Phase 2 — with the script**: run `python3 .agents/scripts/workspace.py doctor` (or the recorded command). It checks
  the tools, the credentials and the added projects; its `problems` are what this skill must fix. The notes below say HOW to search.

**Discoveries are saved, skills are never edited.** Everything learned that was not obvious (the working binary, the
package manager, an install route that worked or failed, the real error text) goes in with
`workspace.py note <key> <value>`. They live in `workspace.local.json` (git-ignored). At the end tell the user they can
send `workspace.py notes` output to the maintainer, who updates the repo; other machines then just pull.

Operating system: `uname -s` (`Linux`, `Darwin`, `MINGW*`/`MSYS*` = Windows with Git Bash). For Linux also read
`/etc/os-release` (ID) to pick the package manager.

For EACH need, search BEFORE concluding it is missing — not only `command -v`:
- **Python**: `python3 --version`, else `python --version` / `py -3 --version`. Then check the SQLite capability with
  one command: `python3 -c "import sqlite3;c=sqlite3.connect(':memory:');c.execute(\"create virtual table t using fts5(x, tokenize='trigram')\")"`.
  Present but too old / no FTS5 → "needs an upgrade" (do not replace silently).
- **Node/npm**: `command -v node npm`; also look for a version manager already in use (`fnm`, `nvm` in `~/.nvm`, `volta`,
  `asdf`, `mise`) and for installations in the usual places (`~/.local/share/fnm`, `~/.volta`, `/usr/local/bin`,
  `/opt/homebrew/bin`, `C:\Program Files\nodejs`). Found but not on PATH → say how to put it on PATH; do not reinstall.
- **clickup-cli**: `command -v clickup-cli`; `clickup-cli --version`. Authentication: `clickup-cli auth whoami`.
- **Also installed**: `command -v rtk ffmpeg jq curl fnm cargo`.
- **Azure PAT**: only whether `~/.config/azure/pat` exists (never read or print it); on POSIX also its mode (`stat`).
- **Package manager** (to use in §5): Linux `dnf` / `apt` / `pacman` / `zypper`; macOS `brew`; Windows `winget`.
- **Privilege route** (§4): Linux `pkexec` (and a running polkit agent / graphical session); macOS `osascript`; Windows
  `winget` itself raises the system UAC dialog.

## 3. Report what was found and the plan

Show a table (need | state: OK / missing / too old / installed but not on PATH | what the skill would do). If nothing is
missing, say so and go to §6. With `plan-only`, stop here.

## 4. Privileges without ever sharing a password

Prefer routes that need NO administrator rights: Homebrew on macOS, a version manager (fnm/volta) or `winget --scope user`
for Node, user-level installs. When administrator rights ARE required:
- **Linux**: run the install through `pkexec <package-manager> install -y <pkg>` — polkit shows the SYSTEM's own password
  dialog, so the password never reaches this chat or any command. If `pkexec` or a graphical session is not available
  (SSH, headless), do NOT try anything else: give the user the exact command and ask them to run it in their OWN terminal
  (outside this session), then continue when they confirm.
- **macOS**: `osascript -e 'do shell script "<cmd>" with administrator privileges'` (native macOS dialog). Prefer `brew`,
  which needs none.
- **Windows**: `winget install …` (it shows the UAC prompt itself).

## 5. Install what is missing (everything, required and optional — no form)

The user already decided: the agent installs what it can, per OS, and asks the user to collaborate ONLY when it cannot
resolve something. So there is no selection form. Install ONE item per Bash call, re-checking right before (a previous step
may have provided it), in this order:

1. **Python** → package manager (`python3` on Linux/macOS, `Python.Python.3.12` via winget on Windows). Too old → upgrade
   through the package manager and say so.
2. **Rust toolchain** (only if `rtk` or `fnm` on Linux needs it and `cargo` is missing) → `rustup` through the package
   manager (`rustup` / `brew install rustup` / `winget install Rustlang.Rustup`), then `rustup default stable`. A C
   linker (`gcc`/`build-essential`/Xcode CLT) is needed to compile; install it through the package manager if missing.
3. **fnm** (the Node version manager) → macOS `brew install fnm`; Windows `winget install Schniz.fnm`; Linux the
   package manager if it ships `fnm`, otherwise `cargo install fnm`. If another version manager (nvm/volta/asdf/mise) is
   ALREADY in use, use it instead of adding fnm.
4. **Node + npm** → `fnm install --lts` and `fnm default lts-latest`; for THIS session load it with
   `eval "$(fnm env --shell bash)"` (PowerShell: `fnm env --use-on-cd | Out-String | Invoke-Expression`). If a fresh login
   shell would not find `node`, append the `fnm env` line to the user's shell profile ONLY when it is not already there,
   and tell the user which file you changed.
5. **clickup-cli** → `npm install -g @nick.bester/clickup-cli` (global install: the hook allows it).
6. **ffmpeg, jq, curl** → package manager.
7. **rtk** → `cargo install --git https://github.com/rtk-ai/rtk` (this is the source of the working install on the
   reference machine). It compiles: give the Bash call `timeout: 600000` and nothing else in that call.

If an install cannot be resolved (no package manager, no native password dialog, a network error, an unsupported OS):
stop THAT item, show the error, give the exact manual command, ask the user to collaborate (§4 for passwords), and
continue with the remaining items.

## 6. Verify and check credentials

- Re-run the §2 checks for everything touched; show the final table.
- **Create/refresh `workspace.local.json`** (the per-machine state, git-ignored): run
  `python3 .agents/scripts/workspace.py doctor --refresh` now that Python and the tools are in place. This is the step
  that INITIALIZES the file on a new machine (the doctor writes it); a later run only updates it. The file is never
  committed. Use the doctor's result as the final table.
- **ClickUp**: if `clickup-cli auth whoami` fails → tell the user to run `clickup-cli setup` in their own terminal (it is
  interactive and asks for their token — it must never be typed here), then re-run this skill.
- **Azure PAT**: if the file is missing → explain that the PAT goes in `~/.config/azure/pat` (mode 600) and is created by
  the user; never ask them to paste it in the chat. If the mode is looser than 600, offer `chmod 600` (POSIX).

## 7. Offer the projects

Last step: run the `workspace-add-project` skill's flow — read `.claude/skills/workspace-add-project/SKILL.md` and follow
it from its first step (it asks which projects to add; the user may pick none). For every project it clones, that flow
runs `workspace-setup-deps.py --workspace <name>`, so the project's packages are installed too.

## 8. Report (in the user's language)

- Per need: found / installed / upgraded / still missing (with the exact next action for the user).
- What the user must do themselves (ClickUp setup, Azure PAT, any command that needed their terminal).
- That the workspace is ready, or exactly what blocks it.

# IMPORTANT
- **Passwords never pass through this conversation** — only native system dialogs (pkexec / osascript / UAC) or the
  user's own terminal.
- Search before installing: a tool living outside PATH is "installed but not on PATH", not "missing".
- `npm install -g …` is a global TOOL install: the `heavy-guard.py` hook allows `-g` / `--global` installs and still denies
  every project dependency install (those go through `workspace-setup-deps.py`).
- Everything is installed without questions (the user decided); the user is asked only when something cannot be resolved.
- Idempotent: running it again with everything present only reports.
- **Anti-Freeze**: run the commands synchronously. No background/polling with waits >10s.
