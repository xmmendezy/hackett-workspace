#!/usr/bin/env python3
"""claude-session-start.py — Claude Code SessionStart hook: bind the session to ONE ticket and its DB record.

Ticket resolution (first match wins):
  1. env var AIX_TICKET (set by the `aix <CODE>` launcher)
  2. the session name (`claude -n <CODE>`), delivered to the hook as `session_title`

Effects (fires on startup / resume / clear / compact, so the binding survives all of them):
  * health: quick integrity check of the knowledge DB and a daily backup (refused if the DB is damaged)
  * adopts the ticket into the knowledge DB if it is not there yet (`kdb.py ensure`: idempotent, verified
    byte by byte; the ticket's markdown files are left untouched and unused from then on)
  * injects `additionalContext` (the ticket, where its content lives and how to read/write it) and a
    short `systemMessage` for the user
  * when the ticket came from the session name, exports AIX_TICKET to Bash through $CLAUDE_ENV_FILE
  * records session_id -> ticket in a small state file for `ticket-path-guard.py`

No ticket bound -> prints nothing (maintenance sessions are unrestricted).
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TICKETS = ROOT / ".agents" / "tickets"
KDB = ROOT / ".agents" / "scripts" / "kdb.py"
CODE_RE = re.compile(r"^[A-Z][A-Z0-9]{1,9}-[0-9]+$")


def state_dir():
    d = Path(tempfile.gettempdir()) / f"aix-claude-{os.getuid()}"
    d.mkdir(mode=0o700, exist_ok=True)
    return d


def kdb(*args, timeout=120):
    try:
        r = subprocess.run([sys.executable, "-I", str(KDB), *args], capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout + r.stderr).strip()
    except Exception as exc:  # never break session start
        return 99, f"{type(exc).__name__}: {exc}"


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        data = {}

    code = (os.environ.get("AIX_TICKET") or "").strip().upper()
    origin = "AIX_TICKET"
    if not code:
        title = (data.get("session_title") or "").strip().upper()
        if CODE_RE.match(title):
            code, origin = title, "session name"
    if not code:
        return
    if not CODE_RE.match(code):
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": f"AIX_TICKET='{code}' is not a valid ticket code; no ticket adopted."}}))
        return

    sid = data.get("session_id")
    if sid:
        try:
            (state_dir() / str(sid)).write_text(code)
        except OSError:
            pass
    env_file = os.environ.get("CLAUDE_ENV_FILE")
    if env_file and origin != "AIX_TICKET":
        try:
            with open(env_file, "a") as fh:
                fh.write(f"export AIX_TICKET='{code}'\n")
        except OSError:
            pass

    source = data.get("source") or "startup"
    banner, ctx = None, None

    hrc, health = kdb("doctor", "--quick", timeout=60)
    if hrc != 0:
        banner = f"WARNING: the ticket database failed its health check — {health.splitlines()[0][:160] if health else 'unknown error'}"
        ctx = (f"Ticket {code} is bound to this session, BUT the knowledge DB failed its health check:\n{health}\n"
               "Do NOT write to the DB. Tell the user in the user's language what happened and offer to run the `/db-health` skill "
               "(it can restore the latest backup, keeping the damaged file). Do not continue ticket work until then.")
    else:
        kdb("backup", "--max-age-hours", "24", timeout=120)  # daily; silently skipped when recent
        rc, out = kdb("ensure", code)
        if rc == 2:  # no ticket folder and nothing in the DB
            banner = f"Ticket {code} bound via {origin}, but it does not exist yet"
            ctx = (f"Ticket {code} is bound to this session (via {origin}) but it has no folder under .agents/tickets/ and is not "
                   "in the DB. Use the `/ticket-create` skill (it asks the user for the content and creates the ticket and its "
                   "three worktrees). Do not work on any other ticket in this session.")
        elif rc != 0:
            banner = f"WARNING: ticket {code} could not be moved to the DB — {out.splitlines()[0][:160] if out else 'unknown error'}"
            ctx = (f"Ticket {code} is bound to this session but moving it to the knowledge DB FAILED:\n{out}\n"
                   "Nothing was changed. Tell the user in the user's language, show the error, and do not work on the ticket until it is fixed.")
        else:
            m = re.match(r"(READY|ADOPTED) (\S+) \(documents=(\d+), attachments=(\d+)", out)
            status, real, docs, atts = (m.groups() if m else ("READY", code, "?", "?"))
            fresh = status == "ADOPTED"
            _rc, st_out = kdb("state", real)
            is_closed = "closed" in st_out.split()
            is_fake = "fake" in st_out.split()
            banner = (f"Ticket {real} adopted ({origin}, {source}){' — CLOSED' if is_closed else ''}{' — FAKE (local only)' if is_fake else ''} — " +
                      (f"moved to the DB just now ({docs} documents verified)" if fresh else f"content in the DB ({docs} documents)"))
            tdir = TICKETS / ("closed" if is_closed else "") / real
            repos = sorted(p.name for p in (tdir / "code").iterdir() if p.is_dir()) if (tdir / "code").is_dir() else []
            closed_note = (
                f"TICKET STATE: {real} is CLOSED (archived: its worktrees were removed, its branches were kept; its content is intact in the DB). "
                f"It is NOT a new ticket: NEVER offer to create it. If the user wants to work on it, offer to RECOVER it with `/ticket-create` "
                f"(it reopens the closed ticket).\n" if is_closed else "")
            if is_fake:
                closed_note += (
                    f"FAKE TICKET: {real} is a local-only ticket (no ClickUp task exists, none must ever be created or touched). "
                    f"NEVER read or write ClickUp for it — no `sync-run`, no `clickup-cli`, no `ticket-sync.py`, no comment publishing, no "
                    f"status changes, even if the user asks (explain that it is fake). Skills skip those steps. It has no sprint points "
                    f"or estimate. Everything else (plans, worktrees, commits, PRs, deploys) works as usual.\n")
            ctx = (
                f"{closed_note}Adopted ticket: {real} (bound via {origin}; session event: {source}). This session works ONLY on {real}; "
                f"never touch another ticket's folder or the main repo checkouts.\n"
                f"STORAGE: the ticket's content (ticket.md, plan.md, plans, comments, commits, docs, pr, reviews) lives in the knowledge DB"
                f"{' — it was moved there just now and verified' if fresh else ''}. The markdown files in .agents/tickets/{real}/ are FROZEN "
                f"copies: NEVER read or edit them (an edit would be ignored). Use the DB:\n"
                f"  read   : python3 .agents/scripts/kdb.py get {real} <name>          (ls {real} lists the names: ticket.md, plan.md, "
                f"plans/<date>.md, comments/<date>.md, commits.md, commits/<date>-<repo>.md, docs.md, pr/…, reviews/…)\n"
                f"  write  : python3 .agents/scripts/kdb.py put {real} <name> --file <temp .md file> --base-rev <N>   (N from `rev {real} <name>`; "
                f"exit 6 = CONFLICT, someone changed it: re-read, merge, put again; every put keeps a revision)\n"
                f"  sync   : python3 .agents/scripts/kdb.py sync-run {real} <pull|push|comment|all> [flags]   (never call ticket-sync.py directly)\n"
                f"Images and other attachments stay as files in .agents/tickets/{real}/assets/ (never inspect raw images; use only the "
                f"existing `assets/<file>.context.md` text via `get`; a file without a context is not needed — never create one for old files).\n"
                f"Code worktrees: {', '.join('.agents/tickets/%s/code/%s/' % (real, r) for r in repos) or 'none yet'}. "
                f"AIX_TICKET={real} is available to Bash. The user browses with /ticket-view /ticket-comments /ticket-plans /ticket-commits /ticket-docs "
                f"/ticket-prs /ticket-reviews /ticket-attachments. If you have not read the ticket in this conversation yet (startup / clear / compact), read ticket.md, "
                f"plan.md, commits.md and the latest comment via `get` now, then state `Adopted ticket: {real}` in your first reply."
            )
    print(json.dumps({
        "systemMessage": banner,  # shown to the user in the terminal; additionalContext goes to Claude
        "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": ctx},
    }))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # never break session start
        print(f"claude-session-start internal error: {exc}", file=sys.stderr)
        sys.exit(0)
