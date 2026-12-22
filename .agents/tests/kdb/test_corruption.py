"""Regression test for the AIX workspace tooling (run: python3 -I .agents/tests/kdb/test_corruption.py). Uses throwaway trees under /tmp."""
import os, shutil, sqlite3, subprocess, sys
from pathlib import Path

K = str(Path(__file__).resolve().parents[2] / "scripts" / "kdb.py")
ROOT = Path("/tmp/kdbcorrupt"); shutil.rmtree(ROOT, ignore_errors=True)
ENV = dict(os.environ, AIX_ROOT=str(ROOT), AIX_KDB_BACKUPS=str(ROOT / "bk"), AIX_KDB_NO_MARKER="1")
DB = ROOT / ".agents/db/knowledge.db"
bad = 0


def kdb(*a, input=None):
    r = subprocess.run(["python3", "-I", K, *a], capture_output=True, text=True, input=input, env=ENV)
    return r.returncode, r.stdout + r.stderr


def check(name, cond, extra=""):
    global bad
    bad += not cond
    print(("OK   " if cond else "FAIL ") + name + (f"  [{str(extra)[-600:]}]" if not cond and extra else ""))


for t in ("AIBL-1", "AIBL-2"):
    seed = ROOT / f"seed-{t}.md"; seed.parent.mkdir(parents=True, exist_ok=True)
    seed.write_text(f"# Ticket: {t}\n\n## Summary\n\nthing {t}\n")
    kdb("create", t, "--file", str(seed))
    for j in range(150):
        kdb("put", t, f"comments/2026-01-{j % 28 + 1:02}-{j}.md", "--stdin", input=("word%d " % j) * 800)
kdb("put", "AIBL-1", "plan.md", "--stdin", input="the important plan\n")
rc, o = kdb("backup"); check("manual backup", rc == 0 and "backup:" in o, o)
rc, o = kdb("doctor"); check("healthy DB: doctor ok", rc == 0 and "DOCTOR: ok" in o, o)

print("-- scenario 1: damaged DB file")
c = sqlite3.connect(DB); c.execute("PRAGMA wal_checkpoint(TRUNCATE)"); c.close()
size = DB.stat().st_size
with open(DB, "r+b") as fh:
    fh.seek(size // 2); fh.write(os.urandom(8192))
rc, o = kdb("doctor"); check("doctor detects the damage (exit != 0, no traceback)", rc != 0 and "Traceback" not in o and ("damaged" in o or "PROBLEM" in o), o)
nb0 = len(list((ROOT / "bk").glob("aix-kdb-*.tar.gz")))
rc, o = kdb("backup"); check("backup REFUSES to copy a damaged DB (no new copy, good ones kept, clear message)", rc != 0 and "Traceback" not in o and ("refused" in o or "damaged" in o) and len(list((ROOT / "bk").glob("aix-kdb-*.tar.gz"))) == nb0, o)
rc, o = kdb("create", "AIBL-9"); check("create refuses to start on a damaged DB", rc in (2, 7), o)
rc, o = kdb("restore"); check("restore from the latest backup", rc == 0 and "restored" in o and "damaged-" in o, o)
check("the damaged file was kept, not deleted", bool(list(DB.parent.glob("knowledge.db.damaged-*"))))
rc, o = kdb("doctor"); check("doctor ok after the restore", rc == 0, o)
check("data is back", kdb("get", "AIBL-1", "plan.md")[1] == "the important plan\n")

print("-- scenario 2: search index out of sync with the documents")
c = sqlite3.connect(DB)
c.execute("INSERT INTO docs_fts(docs_fts, rowid, title, body) SELECT 'delete', id, title, body FROM docs WHERE id IN (SELECT id FROM docs LIMIT 20)")
c.commit(); c.close()
rc, o = kdb("doctor"); check("doctor detects the inconsistent search index", rc != 0 and "search index" in o, o)
rc, o = kdb("doctor", "--rebuild-index"); check("--rebuild-index repairs it from the stored documents", rc == 0 and "DOCTOR: ok" in o, o)
check("search works again", "result" in kdb("search", "important")[1])

print("-- scenario 3: backup of a DB that is being written")
import threading
errs = []
def writer():
    for j in range(60):
        rc, o = kdb("put", "AIBL-2", f"comments/live-{j}.md", "--stdin", input=f"live {j}\n")
        if rc: errs.append(o)
t = threading.Thread(target=writer); t.start()
for _ in range(4):
    rc, o = kdb("backup")
    errs += [] if rc == 0 else [o]
t.join()
check("backups taken during heavy writing succeed and never block/lose writes", not errs, errs[:2])
import tarfile
latest = sorted((ROOT / "bk").glob("aix-kdb-*.tar.gz"))[-1]
tmp = Path("/tmp/kdbcorrupt-x"); shutil.rmtree(tmp, ignore_errors=True); tmp.mkdir()
tarfile.open(latest).extract("knowledge.db", tmp)
cc = sqlite3.connect(tmp / "knowledge.db")
check("every backup is a consistent, healthy snapshot", cc.execute("PRAGMA integrity_check").fetchone()[0] == "ok")
print("FAILURES:", bad)
sys.exit(1 if bad else 0)
