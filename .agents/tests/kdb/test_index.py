"""Regression test for the AIX workspace tooling (run: python3 -I .agents/tests/kdb/test_index.py). Uses throwaway trees under /tmp."""
import json, os, shutil, sqlite3, subprocess, sys, time
from pathlib import Path

ROOT = Path("/tmp/kdbtest")
shutil.rmtree(ROOT, ignore_errors=True)
K = str(Path(__file__).resolve().parents[2] / "scripts" / "kdb.py")
ENV = dict(os.environ, AIX_ROOT=str(ROOT), AIX_KDB=str(ROOT / ".agents/db/knowledge.db"))
bad = 0


def kdb(*args):
    r = subprocess.run(["python3", "-I", K, *args], capture_output=True, text=True, env=ENV)
    return (r.stdout + r.stderr).strip()


def check(name, cond, extra=""):
    global bad
    bad += not cond
    print(("OK   " if cond else "FAIL ") + name + (f"  [{extra}]" if (extra and not cond) else ""))


def w(rel, text):
    p = ROOT / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


T = ".agents/tickets"
w(f"{T}/AIBL-1/ticket.md", "# Ticket: AIBL-1\n\n## Fields\n\n- **Code:** AIBL-1\n- **Status:** `in progress`\n- **Sprint points:** 3\n- **Estimated time:** 4h\n- **Ticket link:** https://x/t/AIBL-1\n\n## Summary\n\nFix the zebra exporter crash.\n")
w(f"{T}/AIBL-1/comments/2026-12-01.md", "Decision: we use the quokka cache.\nDEPLOY token: abcdefghijklmnopqrstuvwxyz0123456789 and Authorization: Bearer abcdef0123456789abcdef0123\n")
w(f"{T}/AIBL-1/plan.md", "# Plan\nUse retries and the aardvark.\n")
w(f"{T}/AIBL-1/assets/img.context.md", "Screenshot of the walrus dashboard.\n")
w(f"{T}/AIBL-1/code/web-ui/node_modules/x/README.md", "SHOULD NOT BE INDEXED walrus\n")
w(f"{T}/AIBL-1/code/web-ui/docs.md", "SHOULD NOT BE INDEXED either\n")
w(f"{T}/closed/AIBL-2/ticket.md", "# Ticket: AIBL-2\n\n## Fields\n\n- **Status:** `done`\n\n## Summary\n\nOld closed work about the quokka.\n")
w(f"{T}/closed/FIX-AIBL-2-PROD/ticket.md", "# Ticket: odd name\n\n## Summary\n\nHotfix for AIBL-2.\n")
w(".agents/releases/2026-12-09/pr/web-ui.md", "# Release PR\nShip the narwhal.\n")

print("-- first run")
out = kdb("index")
check("first index counts", "new=7" in out, out)
check("code/ worktrees pruned", "SHOULD NOT" not in kdb("search", "indexed", "--any") and "no results" in kdb("search", "SHOULD NOT BE INDEXED"))
check("secret masked in search", "abcdefghijklmnopqrstuvwxyz0123456789" not in kdb("search", "token deploy"))
check("bearer masked in show", "abcdef0123456789abcdef0123" not in kdb("show", "comments/2026-12-01.md"))
db = sqlite3.connect(ROOT / ".agents/db/knowledge.db")
check("secret absent from DB bytes", b"abcdefghijklmnopqrstuvwxyz0123456789" not in (ROOT / ".agents/db/knowledge.db").read_bytes())
check("masked count recorded", "masked_secrets=" in kdb("index", "--full"))
lst = kdb("list")
check("list shows status/points", "in progress" in lst and "pts=3" in lst and "FIX-AIBL-2-PROD" in lst, lst)
check("closed ticket listed as closed", "AIBL-2" in kdb("list", "--location", "closed"))
check("release indexed with no ticket", "release" in kdb("search", "narwhal") and "AIBL" not in kdb("search", "narwhal").split("\n")[0].split("[")[0].replace("1.", ""))
check("search --ticket filter", "AIBL-2" not in kdb("search", "quokka", "--ticket", "AIBL-1").replace("AIBL-1", ""))
check("search --not-ticket filter", "AIBL-1 [comment" not in kdb("search", "quokka", "--not-ticket", "AIBL-1"))
check("case-insensitive ticket filter", "AIBL-1" in kdb("search", "zebra", "--ticket", "aibl-1"))
check("substring", "«alru»" in kdb("search", "alru", "--sub"))
check("2-char substring (LIKE path)", "«al»" in kdb("search", "al", "--sub", "--limit", "20"))
check("--kind filter", "image-context" in kdb("search", "walrus", "--kind", "image-context"))
check("odd chars do not crash", "invalid FTS" not in kdb("search", 'foo:bar "x" a/b.ts (c) -d'))

print("-- incremental")
time.sleep(1.1)
w(f"{T}/AIBL-1/plan.md", "# Plan\nUse retries and a platypus.\n")          # modified
w(f"{T}/AIBL-1/comments/2026-12-02.md", "Added a pelican note.\n")            # new
(ROOT / f"{T}/closed/AIBL-2/ticket.md").unlink()                               # removed
out = kdb("index")
check("incremental new/updated/removed", "new=1" in out and "updated=1" in out and "removed=1" in out, out)
check("modified doc searchable", "platypus" in kdb("search", "platypus"))
check("old text gone from FTS", "no results" in kdb("search", "aardvark"), kdb("search", "aardvark"))
check("new doc searchable", "pelican" in kdb("search", "pelican"))
check("removed doc not searchable", "no results" in kdb("search", "Old closed work"))
db = sqlite3.connect(ROOT / ".agents/db/knowledge.db")
try:
    db.execute("INSERT INTO docs_fts(docs_fts) VALUES('integrity-check')")
    db.execute("INSERT INTO docs_tri(docs_tri) VALUES('integrity-check')")
    db.commit(); check("FTS integrity-check", True)
except sqlite3.DatabaseError as e:
    check("FTS integrity-check", False, str(e))
db.close()
out2 = kdb("index")
check("closed ticket row stays (FIX-... still has a ticket.md)", "closed" in kdb("list", "--location", "closed"))
check("second run is a no-op", "unchanged=" in out2 and "new=" not in out2 and "updated=" not in out2, out2)
check("show by id", "# " in kdb("show", "1"))
check("show ambiguous suffix lists candidates", "ambiguous" in kdb("show", "ticket.md"))
check("stats runs", "documents:" in kdb("stats"))
print("FAILURES:", bad)
sys.exit(1 if bad else 0)
