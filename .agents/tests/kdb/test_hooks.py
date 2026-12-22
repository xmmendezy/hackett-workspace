"""Regression test for the AIX workspace tooling (run: python3 -I .agents/tests/kdb/test_hooks.py). Uses throwaway trees under /tmp."""
import json, os, shutil, subprocess, sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "scripts"
ROOT = Path("/tmp/kdbhook"); shutil.rmtree(ROOT, ignore_errors=True)
(ROOT / ".agents/scripts").mkdir(parents=True)
for f in ("kdb.py", "claude-session-start.py", "ticket-path-guard.py"):
    shutil.copy(SRC / f, ROOT / ".agents/scripts" / f)
(ROOT / "workspace.json").write_text('{"repos": [{"name": "web-ui", "path": "web-ui"}]}')
ENV = {k: v for k, v in os.environ.items() if k not in ("AIX_ROOT", "AIX_KDB", "AIX_TICKET", "AIX_KDB_NO_MARKER")}
ENV["AIX_KDB_BACKUPS"] = str(ROOT / "bk")
bad = 0


def check(name, cond, extra=""):
    global bad
    bad += not cond
    print(("OK   " if cond else "FAIL ") + name + (f"  [{str(extra)[:400]}]" if not cond and extra else ""))


def run(script, payload, env_extra=None):
    e = dict(ENV, **(env_extra or {}))
    r = subprocess.run(["python3", "-I", str(ROOT / ".agents/scripts" / script)], input=json.dumps(payload), capture_output=True, text=True, env=e)
    return r.returncode, r.stdout, r.stderr


t = ROOT / ".agents/tickets/AIBL-1"; (t / "code/web-ui").mkdir(parents=True)
(t / "code/web-ui/NOTES.md").write_text("worktree doc\n")
KDB = ROOT / ".agents/scripts/kdb.py"
def kdb(*a, inp=None):
    return subprocess.run(["python3", "-I", str(KDB), *a], input=inp, capture_output=True, text=True, env=dict(ENV, AIX_ROOT=str(ROOT)))
(ROOT / "seed.md").write_text("# Ticket: AIBL-1\n\n## Summary\n\nhello\n")
kdb("create", "AIBL-1", "--file", str(ROOT / "seed.md"))
kdb("put", "AIBL-1", "plan.md", "--stdin", inp="# Plan\nx\n")
kdb("put", "AIBL-1", "comments/2026-12-01.md", "--stdin", inp="a comment\n")

print("-- session start")
rc, o, e = run("claude-session-start.py", {"session_id": "s1", "source": "startup"}, {"AIX_TICKET": "AIBL-1"})
j = json.loads(o)
ctx = j["hookSpecificOutput"]["additionalContext"]
check("hook ok", rc == 0, e)
check("banner shows the ticket is in the DB", "content in the DB" in j["systemMessage"], j["systemMessage"])
check("context: Adopted ticket + STORAGE + how to read/write", "Adopted ticket: AIBL-1" in ctx and "STORAGE" in ctx and "kdb.py get AIBL-1" in ctx and "--base-rev" in ctx and "FROZEN" in ctx, ctx[:300])
check("daily backup taken", len(list((ROOT / "bk").glob("aix-kdb-*.tar.gz"))) >= 1)
rc, o, e = run("claude-session-start.py", {"session_id": "s2", "source": "resume"}, {"AIX_TICKET": "AIBL-1"})
j = json.loads(o)
check("second session: same banner", "content in the DB" in j["systemMessage"], j["systemMessage"])
rc, o, e = run("claude-session-start.py", {"session_id": "s3", "source": "startup", "session_title": "aibl-1"}, {"CLAUDE_ENV_FILE": str(ROOT / "envf")})
check("ticket from the session name only + exported to Bash", "AIBL-1" in json.loads(o)["systemMessage"] and "AIX_TICKET='AIBL-1'" in (ROOT / "envf").read_text())
rc, o, e = run("claude-session-start.py", {"session_id": "s4", "source": "startup"}, {"AIX_TICKET": "NOPE-9"})
check("unknown ticket: told to create it", "does not exist yet" in json.loads(o)["systemMessage"], o)
rc, o, e = run("claude-session-start.py", {"session_id": "s5", "source": "startup", "session_title": "just a name"})
check("no ticket: silent", rc == 0 and o.strip() == "")

print("-- guard: markdown in a ticket folder is refused (documents live in the DB)")
def g(path, tool="Edit", sid="s1"):
    rc, o, e = run("ticket-path-guard.py", {"tool_name": tool, "tool_input": {"file_path": str(ROOT / path)}, "cwd": str(ROOT), "session_id": sid}, {"AIX_TICKET": "AIBL-1"})
    return json.loads(o)["hookSpecificOutput"]["permissionDecisionReason"] if o.strip() else None
r = g(".agents/tickets/AIBL-1/plan.md")
check("Edit plan.md in the ticket folder is denied and points to the DB", r and "lives in the knowledge DB" in r and "kdb.py put AIBL-1 plan.md" in r, r)
check("Write comments/x.md denied too", g(".agents/tickets/AIBL-1/comments/new.md", "Write") is not None)
check("worktree markdown (code/) is NOT affected", g(".agents/tickets/AIBL-1/code/web-ui/NOTES.md") is None)
check("non-markdown files in the ticket folder are not affected", g(".agents/tickets/AIBL-1/assets/data.json") is None)
check("other guards unchanged: main repo checkout still denied", g("web-ui/src/a.ts") is not None)

print("-- DB damaged: the session says so instead of working on it")
db = ROOT / ".agents/db/knowledge.db"
import sqlite3
c = sqlite3.connect(db); c.execute("PRAGMA wal_checkpoint(TRUNCATE)"); c.close()
with open(db, "r+b") as fh:
    fh.seek(db.stat().st_size // 3); fh.write(os.urandom(16384))
rc, o, e = run("claude-session-start.py", {"session_id": "s6", "source": "startup"}, {"AIX_TICKET": "AIBL-1"})
j = json.loads(o)
check("warns the user and tells Claude not to write", rc == 0 and "WARNING" in j["systemMessage"] and "Do NOT write" in j["hookSpecificOutput"]["additionalContext"] and "/db-health" in j["hookSpecificOutput"]["additionalContext"], o[:300])
print("FAILURES:", bad)
sys.exit(1 if bad else 0)
