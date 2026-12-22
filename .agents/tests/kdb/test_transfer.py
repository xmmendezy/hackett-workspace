"""Regression test: create / close / reopen / state, fake tickets, export-zip / import-zip (merge).
Run: python3 -I .agents/tests/kdb/test_transfer.py. Throwaway trees under /tmp."""
import os, shutil, sqlite3, subprocess, sys, zipfile, json
from pathlib import Path

K = str(Path(__file__).resolve().parents[2] / "scripts" / "kdb.py")
A, B = Path("/tmp/kdbxfer-a"), Path("/tmp/kdbxfer-b")
for d in (A, B):
    shutil.rmtree(d, ignore_errors=True); d.mkdir(parents=True)
bad = 0


def env(root):
    return dict(os.environ, AIX_ROOT=str(root), AIX_KDB_BACKUPS=str(root / "bk"), AIX_KDB_TRANSFER=str(root / "transfer"))


def kdb(root, *a, input=None):
    r = subprocess.run(["python3", "-I", K, *a], capture_output=True, text=True, input=input, env=env(root))
    return r.returncode, r.stdout + r.stderr


def check(name, cond, extra=""):
    global bad
    bad += not cond
    print(("OK   " if cond else "FAIL ") + name + (f"  [{str(extra)[-400:]}]" if not cond and extra else ""))


def asset(root, code, name, data):
    p = root / ".agents/tickets" / code / name; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(data)
    import hashlib
    c = sqlite3.connect(root / ".agents/db/knowledge.db")
    c.execute("INSERT INTO attachments(ticket, name, store_path, sha256, size, added_at) VALUES (?,?,?,?,?,'2026-12-01')",
              (code, name, p.relative_to(root).as_posix(), hashlib.sha256(data).hexdigest(), len(data)))
    c.commit(); c.close()


(A / "seed.md").write_text("# Ticket: AIBL-10\n\n## Fields\n\n- **Status:** `in progress`\n\n## Summary\n\nSeed\n")
print("-- create / state / close / reopen")
check("create", kdb(A, "create", "AIBL-10", "--file", str(A / "seed.md"))[1].startswith("CREATED AIBL-10"))
check("create twice refused", kdb(A, "create", "AIBL-10")[0] == 3)
check("bad code refused", kdb(A, "create", "nope")[0] != 0)
check("state open/none", kdb(A, "state", "AIBL-10")[1].strip() == "open" and kdb(A, "state", "AIBL-99")[1].strip() == "none")
kdb(A, "put", "AIBL-10", "plan.md", "--stdin", input="plan v1\n")
kdb(A, "put", "AIBL-10", "plan.md", "--stdin", input="plan v2\n")
asset(A, "AIBL-10", "assets/a.png", b"\x89PNG" * 50)
kdb(A, "create", "AIBL-11", "--file", str(A / "seed.md"))
check("close", kdb(A, "close", "AIBL-11")[0] == 0 and kdb(A, "state", "AIBL-11")[1].strip() == "closed")
check("reopen", kdb(A, "reopen", "AIBL-11")[0] == 0 and kdb(A, "state", "AIBL-11")[1].strip() == "open")
check("reopen of an open ticket refused", kdb(A, "reopen", "AIBL-11")[0] != 0)

print("-- fake tickets never reach ClickUp and do not travel")
c = sqlite3.connect(A / ".agents/db/knowledge.db"); c.execute("UPDATE tickets SET fake=1 WHERE code='AIBL-11'"); c.commit(); c.close()
check("state shows fake", "fake" in kdb(A, "state", "AIBL-11")[1])
rc, o = kdb(A, "sync-run", "AIBL-11", "pull")
check("sync-run on a fake ticket exits 5", rc == 5 and "FAKE" in o, o)
rc, o = kdb(A, "export-zip", "--to", str(A / "all.zip"))
check("export with no codes = all, without fakes", rc == 0 and zipfile.ZipFile(A / "all.zip").namelist().count("tickets/AIBL-10/ticket.json") == 1 and "tickets/AIBL-11/ticket.json" not in zipfile.ZipFile(A / "all.zip").namelist(), o)
check("explicit fake code without the flag refused", kdb(A, "export-zip", "AIBL-11", "--to", str(A / "x.zip"))[0] != 0)
rc, o = kdb(A, "export-zip", "AIBL-11", "--include-fake", "--to", str(A / "f.zip"))
check("--include-fake exports it", rc == 0 and "tickets/AIBL-11/ticket.json" in zipfile.ZipFile(A / "f.zip").namelist(), o)

print("-- import is a merge")
rc, o = kdb(B, "import-zip", str(A / "all.zip"), "--dry-run")
check("dry-run changes nothing", rc == 0 and kdb(B, "state", "AIBL-10")[1].strip() == "none", o)
rc, o = kdb(B, "import-zip", str(A / "all.zip"))
check("import creates the ticket with its history", rc == 0 and kdb(B, "get", "AIBL-10", "plan.md")[1] == "plan v2\n" and kdb(B, "get", "AIBL-10", "plan.md", "--rev", "1")[1] == "plan v1\n", o)
check("asset file restored", (B / ".agents/tickets/AIBL-10/assets/a.png").read_bytes() == b"\x89PNG" * 50)
check("re-import is a no-op", kdb(B, "import-zip", str(A / "all.zip"))[0] == 0 and kdb(B, "rev", "AIBL-10", "plan.md")[1].strip() == "2")
kdb(A, "put", "AIBL-10", "plan.md", "--stdin", input="plan v3\n")
kdb(A, "export-zip", "AIBL-10", "--to", str(A / "one.zip"))
kdb(B, "import-zip", str(A / "one.zip"))
check("newer history is appended", kdb(B, "get", "AIBL-10", "plan.md")[1] == "plan v3\n" and kdb(B, "rev", "AIBL-10", "plan.md")[1].strip() == "3")
kdb(B, "put", "AIBL-10", "plan.md", "--stdin", input="B local\n")
kdb(A, "put", "AIBL-10", "plan.md", "--stdin", input="A diverged\n")
kdb(A, "export-zip", "AIBL-10", "--to", str(A / "div.zip"))
rc, o = kdb(B, "import-zip", str(A / "div.zip"))
check("diverged: local kept, imported text stored under conflicts/", kdb(B, "get", "AIBL-10", "plan.md")[1] == "B local\n" and "CONFLICT" in o and "conflicts/" in kdb(B, "ls", "AIBL-10")[1], o)
print("-- diverged commit index is unioned, never a conflict")
kdb(A, "put", "AIBL-10", "commits.md", "--stdin", input="### web-ui\n- aaaaaaa1 — feat: one\n\n### app-api\n- No commits\n")
kdb(A, "export-zip", "AIBL-10", "--to", str(A / "c1.zip")); kdb(B, "import-zip", str(A / "c1.zip"))
kdb(B, "put", "AIBL-10", "commits.md", "--stdin", input="### web-ui\n- aaaaaaa1 — feat: one\n- bbbbbbb2 — fix: from B\n\n### app-api\n- No commits\n")
kdb(A, "put", "AIBL-10", "commits.md", "--stdin", input="### web-ui\n- aaaaaaa1 — feat: one\n- ccccccc3 — fix: from A\n\n### app-api\n- ddddddd4 — feat: api\n")
kdb(A, "export-zip", "AIBL-10", "--to", str(A / "c2.zip"))
rc, o = kdb(B, "import-zip", str(A / "c2.zip"))
cm = kdb(B, "get", "AIBL-10", "commits.md")[1]
check("commit index merged, no conflict", rc == 0 and "merged commits.md (+2" in o and "CONFLICT commits.md" not in o, o)
check("all commits of both sides present once", all(x in cm for x in ("aaaaaaa1", "bbbbbbb2", "ccccccc3", "ddddddd4")) and cm.count("aaaaaaa1") == 1 and "No commits" not in cm, cm)
check("re-import of the same ZIP changes nothing", "merged commits.md" not in kdb(B, "import-zip", str(A / "c2.zip"))[1])
kdb(B, "import-zip", str(A / "f.zip"))
c = sqlite3.connect(B / ".agents/db/knowledge.db")
check("fake flag travels with the ticket", c.execute("select fake from tickets where code='AIBL-11'").fetchone() == (1,))
c.close()
print("FAILURES:", bad)
sys.exit(1 if bad else 0)
