#!/usr/bin/env python3
"""ticket-path-guard.py — Claude Code PreToolUse hook (Edit|Write|MultiEdit|NotebookEdit).

One session = one ticket. When the session is bound to a ticket (env AIX_TICKET, or the state file
written by claude-session-start.py for this session_id), file edits are denied when they target:
  * another ticket's folder (`.agents/tickets/<OTHER>/...`, including `closed/`)
  * the main repo checkouts (the project folders listed in workspace.json) — ticket code lives ONLY in its
    worktree `.agents/tickets/<CODE>/code/<repo>/`
Everything else is allowed (shared `.agents/` files, /tmp, the ticket's own folder, ...).

This is a safety net for the Edit/Write tools, not a sandbox: Bash can still write anywhere.
Sessions with no bound ticket (maintenance) are unrestricted.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2].resolve()


def _main_repos():
    """Project folders of workspace.json (the main checkouts)."""
    try:
        repos = json.loads((ROOT / "workspace.json").read_text(encoding="utf-8")).get("repos", [])
    except (OSError, ValueError):
        return set()
    return {(r.get("path") or r.get("name")) for r in repos if r.get("name")}


MAIN_REPOS = _main_repos()
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}


def bound_ticket(data):
    code = (os.environ.get("AIX_TICKET") or "").strip().upper()
    if code:
        return code
    sid = data.get("session_id")
    if sid:
        f = Path(tempfile.gettempdir()) / f"aix-claude-{os.getuid()}" / str(sid)
        try:
            return f.read_text().strip().upper()
        except OSError:
            return ""
    return ""


def deny(reason):
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}}))


def main():
    data = json.load(sys.stdin)
    if data.get("tool_name") not in EDIT_TOOLS:
        return
    code = bound_ticket(data)
    if not code:
        return
    ti = data.get("tool_input") or {}
    raw = ti.get("file_path") or ti.get("notebook_path") or ""
    if not raw:
        return
    cwd = data.get("cwd") or os.getcwd()
    path = Path(os.path.realpath(raw if os.path.isabs(raw) else os.path.join(cwd, raw)))
    try:
        parts = path.relative_to(ROOT).parts
    except ValueError:
        return  # outside the workspace
    if not parts:
        return
    if parts[0] in MAIN_REPOS:
        deny(f"ticket-path-guard: session is bound to {code}. Ticket code lives ONLY in its "
             f"worktree `.agents/tickets/{code}/code/{parts[0]}/`; never edit the main checkout "
             f"`{parts[0]}/`.")
        return
    # A ticket already stored in the DB: its markdown files are frozen copies. Editing them would be
    # silently ignored, so refuse and point at the DB (code worktrees `code/` are not affected).
    if len(parts) >= 4 and parts[0] == ".agents" and parts[1] == "tickets" and path.suffix == ".md":
        base = ROOT / ".agents" / "tickets" / (parts[2] if parts[2] != "closed" else "closed/" + parts[3])
        rest = parts[3:] if parts[2] != "closed" else parts[4:]
        if rest and rest[0] != "code" and (base / "MIGRATED_TO_DB.txt").exists():
            deny(f"ticket-path-guard: `{'/'.join(rest)}` of {base.name} lives in the knowledge DB now; this file is a frozen "
                 "copy and edits to it are ignored. Write it with `python3 .agents/scripts/kdb.py put "
                 f"{base.name} {'/'.join(rest)} --file <temp file> --base-rev <N>` (read the current text with `get`).")
            return
    if len(parts) >= 3 and parts[0] == ".agents" and parts[1] == "tickets" and parts[2] != code:
        other = parts[2] if parts[2] != "closed" else "closed/" + (parts[3] if len(parts) > 3 else "")
        deny(f"ticket-path-guard: session is bound to {code}; refusing to edit `{other}`. "
             "Open that ticket in its own session (`aix <CODE>`).")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ticket-path-guard internal error: {exc}", file=sys.stderr)
        sys.exit(0)
