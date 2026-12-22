# Cross-platform checklist (macOS and Windows)

The tooling is written to run on Linux, macOS and Windows (Python standard library only), but it has only been
verified end to end on Linux. Run this list on a clean macOS and a clean Windows machine. Everything goes through the
skills and the `aix` launcher; nothing here is typed by hand except where a step says so.

For every step note: OK / FAIL, and on FAIL the exact message. The doctor and the skills already save discoveries in
`workspace.local.json` (`python3 .agents/scripts/workspace.py notes` prints them); hand those to the maintainer.

Legend: **[core]** the workspace cannot work without it · **[creds]** needs real credentials, so use the minimal check
given instead of a full run.

## 0. Machine

- [ ] Git, Python >= 3.9 and Claude Code are installed (Windows: `py -3` works).
- [ ] Open `claude` at the workspace root.
- [ ] `claude` starts without hook errors (the `SessionStart` hook prints nothing alarming). **[core]**

## 1. Setup and doctor

- [ ] `/workspace-setup` installs what is missing (Node, clickup-cli, optional tools) without asking for a password in
      the chat; privileges come from the OS dialog. **[core]**
- [ ] `/workspace-doctor` prints the table. Expected: every required tool `ok`; optional tools may be missing.
- [ ] Python check: state `ok` (SQLite with FTS5 trigram; if the SQLite of that Python is too old the doctor reports
      `too_old`).
- [ ] Azure PAT: put the file at `~/.config/azure/pat` (Windows: `%USERPROFILE%\.config\azure\pat`). Expected: on
      macOS the doctor wants mode 600 (`chmod-pat` repairs it); on Windows the mode is not checked. **[creds]**
- [ ] `clickup-cli` login is checked (cache 24 h); `/workspace-doctor --refresh` re-checks it. **[creds]**

## 2. Projects and identity

- [ ] `/workspace-add-project`: with one candidate there is no form; with several, "All" is the first option.
- [ ] A project is cloned (path with spaces or a long Windows path: note any failure), branches `dev` and `production`
      exist locally, `dev` is checked out. **[creds]** (needs the PAT; without it expect "not cloned (no PAT)")
- [ ] The identity is saved from the IOP MCP `whoami` and written to the LOCAL git config of each project:
      `git -C <project> config --local user.name` shows it; the machine's global git config is unchanged.
- [ ] `/workspace-doctor` reports no `git-identity` problem.

## 3. Launcher and sessions

- [ ] `./aix <CODE>` (macOS) / `.\aix.ps1 <CODE>` (Windows) opens a session at the workspace root and the first reply
      states `Adopted ticket: <CODE>`. **[core]**
- [ ] Closing and running it again resumes the same session (same name `<CODE>`).
- [ ] An unknown code offers `/ticket-create` instead of failing.

## 4. Database

- [ ] `/db-health` is OK on a fresh machine (the DB is created on first use).
- [ ] `/ticket-create` on a test ticket creates the record and the worktree under
      `.agents/tickets/<CODE>/code/<repo>/`. **[creds]** for the ClickUp pull; without it check the record and worktree only.
- [ ] `/ticket-view`, `/ticket-comments --list` and `/ticket-search <word>` answer from the DB.
- [ ] Run the DB tests: ask the agent to run the scripts in `.agents/tests/kdb/` one at a time (they are heavy:
      through `safe-run.py`). Expect `test_store`, `test_transfer`, `test_hooks`, `test_corruption` and `test_stress` to pass.
      `test_launcher.py` and the heavy-guard tests were only run on Linux: note which ones fail on macOS and Windows.

## 5. Heavy-command guard

- [ ] In a worktree with dependencies installed, `/check` runs through `safe-run.py` and ends with
      `VERDICT=OK EXIT=0` or a real error, never with the guard itself failing. **[core]**
- [ ] Two heavy commands at once: the second one gets `VERDICT=LOCK_BUSY` (Windows uses `msvcrt.locking`).
- [ ] The memory guard reads free memory (macOS `vm_stat`, Windows `GlobalMemoryStatusEx`). The thermal guard and the
      CPU cap exist only on Linux: on macOS and Windows only timeout and memory apply (expected, not a failure).
- [ ] Killing a heavy command (Ctrl+C) leaves no orphan process (`node`, `tsc`, `pytest`) and releases the lock.
- [ ] `/check-full` on one project: build plus the startup smoke (`app-smoke.py`). `SMOKE=EXTERNAL` is acceptable
      when the cause is missing environment or infra.

## 6. Git and PR flow (use a throwaway ticket)

- [ ] `/git-commit` writes the commit with the local identity (check `git log -1 --format=%an,%ae` in the worktree).
- [ ] `/git-sync-from-dev` merges `origin/dev` into the work branch.
- [ ] `/deploy-dev` and `/deploy-iop` (**[creds]**, push and PR): verify at least that the chain reaches the comment
      step by itself and shows its confirmation question, with no "only you can launch it" message.

## 7. Windows-only

- [ ] Paths with backslashes in the `ticket-path-guard.py` hook: editing a file inside
      `.agents\tickets\<CODE>\code\<repo>\` is allowed; the main checkout and another ticket's folder are denied.
- [ ] `rtk` output compaction works or degrades silently (`AIX_RTK=0` disables it).
- [ ] CRLF: files written by the scripts (`workspace.local.json`, exported documents) open fine and `git status` shows
      no unexpected whole-file changes.

## 8. macOS-only

- [ ] Homebrew paths (`/opt/homebrew/bin`) are found by the doctor even when not on `PATH` (`not_on_path` hint).
- [ ] Case-insensitive file system: nothing breaks when a ticket folder is addressed with different casing.

## Reporting

Send the maintainer the failed steps plus the output of `python3 .agents/scripts/workspace.py notes`. Do not paste
tokens, the PAT or passwords anywhere.
