"""Regression test for the AIX workspace tooling (run: python3 -I .agents/tests/kdb/test_store.py). Uses throwaway trees under /tmp."""
import filecmp, json, os, shutil, sqlite3, subprocess, sys, tarfile, threading
from pathlib import Path

ROOT = Path("/tmp/kdb6b")
shutil.rmtree(ROOT, ignore_errors=True)
K = str(Path(__file__).resolve().parents[2] / "scripts" / "kdb.py")
BK = ROOT / "backups"
ENV = dict(os.environ, AIX_ROOT=str(ROOT), AIX_KDB_BACKUPS=str(BK))
bad = 0


def kdb(*args, input=None, env=None, check_rc=False):
    r = subprocess.run(["python3", "-I", K, *args], capture_output=True, text=True, input=input, env=env or ENV)
    return r.returncode, (r.stdout + r.stderr)


def out(*a, **k):
    return kdb(*a, **k)[1]


def check(name, cond, extra=""):
    global bad
    bad += not cond
    print(("OK   " if cond else "FAIL ") + name + (f"  [{extra[:300]}]" if (extra and not cond) else ""))


def ticket_row_migrated(code):
    c = sqlite3.connect(ROOT / ".agents/db/knowledge.db")
    r = c.execute("select migrated_at is not null from tickets where code=?", (code,)).fetchone()
    c.close()
    return bool(r and r[0])


def w(rel, data):
    p = ROOT / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    (p.write_bytes if isinstance(data, bytes) else p.write_text)(data)
    return p


T = ".agents/tickets"
TKT = ("# Ticket: AIBL-1\n\n## Fields\n\n- **Code:** AIBL-1\n- **Status:** `in progress`\n- **Sprint points:** 3\n"
       "- **Estimated time:** 4h\n\n## Summary\n\nFix the zebra exporter — ñandú crash (unicode ✓).\r\nCRLF line.\n")
w(f"{T}/AIBL-1/ticket.md", TKT)
w(f"{T}/AIBL-1/plan.md", "# Plan\nUse retries. Authorization: Bearer abcdef0123456789abcdef0123456789\n")
w(f"{T}/AIBL-1/plans/2026-12-01.md", "# Old plan\nuse the aardvark\n")
w(f"{T}/AIBL-1/comments/2026-12-01.md", "Decision: quokka cache.\n")
w(f"{T}/AIBL-1/assets/img.png", bytes(range(256)) * 20)
w(f"{T}/AIBL-1/assets/img.context.md", "walrus dashboard screenshot\n")
w(f"{T}/AIBL-1/assets/data.json", '{"k": 1}')
w(f"{T}/AIBL-1/sync.json", '{"date_updated": "123", "comments": {}}')
w(f"{T}/AIBL-1/.session", "123 456")
w(f"{T}/AIBL-1/code/web-ui/README.md", "worktree, must be ignored\n")
w(f"{T}/AIBL-2/ticket.md", "# Ticket: AIBL-2\n\n## Fields\n\n- **Status:** `to do`\n\n## Summary\n\nLegacy ticket, never adopted.\n")
w(f"{T}/closed/AIBL-3/ticket.md", "# Ticket: AIBL-3\n\n## Summary\n\nClosed quokka work.\n")

print("-- adoption")
rc, o = kdb("ensure", "AIBL-1")
check("ensure adopts", rc == 0 and o.startswith("ADOPTED AIBL-1") and "documents=5" in o and "attachments=2" in o, o)
check("marker written", (ROOT / T / "AIBL-1/MIGRATED_TO_DB.txt").exists())
check("backup made before adopting", len(list(BK.glob("aix-kdb-*.tar.gz"))) == 1)
rc, o = kdb("ensure", "aibl-1")
check("ensure is idempotent (case-insensitive)", o.startswith("READY AIBL-1"), o)
for rel in ("ticket.md", "plan.md", "plans/2026-12-01.md", "comments/2026-12-01.md", "assets/img.context.md"):
    r = subprocess.run(["python3", "-I", K, "get", "AIBL-1", rel], capture_output=True, env=ENV)
    check(f"get {rel} is byte-identical", r.stdout == (ROOT / T / "AIBL-1" / rel).read_bytes(), str(r.stderr))
check("raw secret kept in the stored document", "abcdef0123456789abcdef0123456789" in out("get", "AIBL-1", "plan.md"))
check("secret masked in search/show", "abcdef0123456789abcdef0123456789" not in out("search", "retries") + out("show", "AIBL-1/plan.md"))
db = sqlite3.connect(ROOT / ".agents/db/knowledge.db"); db.row_factory = sqlite3.Row
check("every doc has revision 1", db.execute("select count(*) from docs d where ticket='AIBL-1' and not exists(select 1 from revisions r where r.doc_id=d.id and r.rev=1)").fetchone()[0] == 0)
check("worktree markdown not imported", db.execute("select count(*) from docs where body like '%worktree, must%'").fetchone()[0] == 0)
check("binaries are referenced, NOT copied into the DB", db.execute("select count(*) from attachments where ticket='AIBL-1'").fetchone()[0] == 2 and not (ROOT / ".agents/db/assets").exists() and db.execute("select store_path from attachments where name='assets/img.png'").fetchone()[0] == ".agents/tickets/AIBL-1/assets/img.png")
check("adoption created no context files", not list((ROOT / T / "AIBL-1").rglob("*.context.md.new")) and len(list((ROOT / T / "AIBL-1/assets").glob("*.context.md"))) == 1)
check("sync state stored", json.loads(db.execute("select state from sync_state where ticket='AIBL-1'").fetchone()[0])["date_updated"] == "123")
check("ticket row migrated + fields parsed", dict(db.execute("select status, points, migrated_at is not null m from tickets where code='AIBL-1'").fetchone()) == {"status": "in progress", "points": "3", "m": 1})
db.close()

print("-- the DB is the store: legacy files are ignored")
(ROOT / T / "AIBL-1/plan.md").write_text("EDITED OUTSIDE THE DB\n")
(ROOT / T / "AIBL-1/comments/2026-12-01.md").unlink()
out("index")
check("edited legacy file does not leak in", "EDITED OUTSIDE" not in out("get", "AIBL-1", "plan.md"))
check("deleted legacy file keeps its DB doc", "quokka" in out("get", "AIBL-1", "comments/2026-12-01.md"))
check("list marks [db]", "[db]" in out("list", "--no-refresh") and "AIBL-2" in out("list"))
check("non-migrated ticket still indexed from files", "AIBL-2" in out("search", "never adopted"))
check("get on a non-migrated ticket is refused", kdb("get", "AIBL-2", "ticket.md")[0] == 4)

print("-- put / revisions")
rc, o = kdb("put", "AIBL-1", "comments/2026-12-16.md", "--stdin", "--note", "first", input="new pelican note\n")
check("put creates", o.startswith("new AIBL-1/comments/2026-12-16.md rev 1"), o)
check("put same content = unchanged", out("put", "AIBL-1", "comments/2026-12-16.md", "--stdin", input="new pelican note\n").startswith("unchanged"))
check("put changed = revision 2", "updated AIBL-1/comments/2026-12-16.md rev 2" in out("put", "AIBL-1", "comments/2026-12-16.md", "--stdin", "--note", "second", input="new pelican note v2\n"))
check("get latest", out("get", "AIBL-1", "comments/2026-12-16.md") == "new pelican note v2\n")
check("get --rev 1", out("get", "AIBL-1", "comments/2026-12-16.md", "--rev", "1") == "new pelican note\n")
h = out("history", "AIBL-1", "comments/2026-12-16.md")
check("history lists both", "rev 1" in h and "rev 2" in h and "second" in h, h)
check("search sees new revision only", "pelican" in out("search", "pelican") and "no results" in out("search", "pelican note\\b ZZZ"))
check("put with a bad name refused", kdb("put", "AIBL-1", "../x.md", "--stdin", input="x")[0] != 0)
rc, o = kdb("put", "AIBL-1", "ticket.md", "--stdin", input=TKT.replace("`in progress`", "`testing`"))
check("put ticket.md refreshes ticket fields", "testing" in out("list", "--no-refresh"), o)
check("ls works", "plan.md" in out("ls", "AIBL-1") and "attachments (files): 2" in out("ls", "AIBL-1"))

print("-- export round trip")
shutil.rmtree("/tmp/kdb6b-export", ignore_errors=True)
out("export", "AIBL-1", "--to", "/tmp/kdb6b-export")
check("exported attachments identical", (Path("/tmp/kdb6b-export/assets/img.png").read_bytes() == (ROOT / T / "AIBL-1/assets/img.png").read_bytes()) and Path("/tmp/kdb6b-export/sync.json").read_text() == '{"date_updated": "123", "comments": {}}')
check("exported doc = latest revision", Path("/tmp/kdb6b-export/comments/2026-12-16.md").read_text() == "new pelican note v2\n")

print("-- sync-run with a fake ticket-sync.py (stage -> run -> store -> cleanup)")
w(".agents/scripts/ticket-sync.py", """import os, sys
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
cmd, code = sys.argv[1], sys.argv[2]
print(f"FAKE SYNC root={ROOT} cmd={cmd} code={code} args={' '.join(sys.argv[1:])}")
if cmd != "pull":
    sys.exit(0)
t = os.path.join(ROOT, ".agents", "tickets", code)
open(os.path.join(t, "comments", "2026-12-17.md"), "w").write("pulled comment\\n")
if os.path.islink(os.path.join(t, "assets", "img.png")):
    print("STAGED img.png IS A LINK")
p = os.path.join(t, "ticket.md")
data = open(p, "rb").read().replace(b"Fix the zebra", b"Fix the ZEBRA")
open(p, "wb").write(data)
open(os.path.join(t, "assets", "new.bin"), "w").write("newfile")
open(os.path.join(t, "sync.json"), "w").write('{"date_updated": "999"}\\n')
sys.exit(6 if len(sys.argv) > 3 and sys.argv[3] == "--fail" else 0)
""")
(ROOT / ".agents/clickup.json").write_text("{}")
rc, o = kdb("sync-run", "AIBL-1", "pull")
check("script ran on a temp root, rc 0", rc == 0 and "FAKE SYNC root=/tmp/aix-sync-" in o, o)
check("staging links the binaries instead of copying them", "STAGED img.png IS A LINK" in o, o)
check("changes stored", "new comments/2026-12-17.md" in o and "updated ticket.md" in o and "new attachment assets/new.bin" in o and "updated sync state" in o, o)
check("DB has the new content", out("get", "AIBL-1", "comments/2026-12-17.md") == "pulled comment\n" and "ZEBRA" in out("get", "AIBL-1", "ticket.md"))
check("text is NOT written to the ticket folder; the new binary IS (it cannot live in the DB)", not (ROOT / T / "AIBL-1/comments/2026-12-17.md").exists() and (ROOT / T / "AIBL-1/assets/new.bin").read_bytes() == b"newfile")
check("pull ran with --no-analyze (old images are not 'pending')", "--no-analyze" in o, o)
check("temp staging removed", not list(Path("/tmp").glob("aix-sync-*")))
rc, o = kdb("sync-run", "AIBL-1", "pull", "--fail")
check("script exit code propagates", rc == 6, o)
rc, o = kdb("sync-run", "AIBL-1", "status")
check("read-only subcommand stores nothing", rc == 0 and "no changes" in o, o)

print("-- failure leaves nothing behind")
w(f"{T}/AIBL-4/ticket.md", b"# Ticket\n\xff\xfe invalid utf8\n")
rc, o = kdb("ensure", "AIBL-4")
db = sqlite3.connect(ROOT / ".agents/db/knowledge.db")
check("non-UTF-8 aborts adoption", rc == 5 and "ABORTED" in o, o)
check("no partial rows / marker", db.execute("select count(*) from docs where ticket='AIBL-4' and source='db'").fetchone()[0] == 0 and not (ROOT / T / "AIBL-4/MIGRATED_TO_DB.txt").exists())
check("unknown ticket", kdb("ensure", "NOPE-1")[0] == 2)
db.close()

print("-- concurrent writers (revision numbers must not collide)")
procs = [subprocess.Popen(["python3", "-I", K, "put", "AIBL-1", "plan.md", "--stdin", "--author", f"w{i}"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=ENV, text=True) for i in range(8)]
res = []
for i, pr in enumerate(procs):
    o, e = pr.communicate(f"concurrent version {i}\n")
    res.append((pr.returncode, o + e))
check("8 parallel puts all succeed", all(rc == 0 for rc, _ in res), str(res))
db = sqlite3.connect(ROOT / ".agents/db/knowledge.db")
revs = [r[0] for r in db.execute("select r.rev from revisions r join docs d on d.id=r.doc_id where d.ticket='AIBL-1' and d.name='plan.md' order by r.rev")]
check("revisions are 1..9 without gaps", revs == list(range(1, 10)), str(revs))
try:
    db.execute("INSERT INTO docs_fts(docs_fts) VALUES('integrity-check')"); db.execute("INSERT INTO docs_tri(docs_tri) VALUES('integrity-check')"); db.commit(); ok = True
except sqlite3.DatabaseError as e:
    ok = False
check("FTS integrity", ok)
db.close()

print("-- browse (what /comments /plans ... call)")
env_b = dict(ENV, AIX_TICKET="AIBL-1")
def br(*a): return kdb("browse", *a, env=env_b)[1]
w(f"{T}/AIBL-1/assets/plain.png", b"\x89PNG-no-context")
out("put", "AIBL-1", "comments/2026-12-16-2.md", "--stdin", input="---\nauthor: Ana\n---\nsecond comment of the day\n")
check("comments --count", br("comments", "--count").strip() == "4", br("comments", "--count"))
lst = br("comments", "--list")
check("comments --list: total + numbered + preview", "4 total" in lst and "  1 " in lst and "Ana: second comment of the day" in lst, lst)
check("comments --last is the newest", "pulled comment" in br("comments", "--last"))
check("comments <#>", "quokka" in br("comments", "1"))
check("comments <date> ambiguous is explained", "ambiguous" in br("comments", "2026-12-16"))
check("comments <name stem>", "pelican" in br("comments", "2026-12-16"[:0] + "comments/2026-12-16.md"))
check("plans = current plan", "concurrent version" in br("plans"))
pl = br("plans", "--list")
check("plans --list: old plan files first, current last", pl.index("plans/2026-12-01.md") < pl.index("plan.md rev 9 (current)"), pl)
check("plans r1 = first revision", "Use retries" in br("plans", "r1"))
check("plans --all shows everything", "aardvark" in br("plans", "--all") and "concurrent version" in br("plans", "--all"))
check("ticket --fields stops before the summary", "Status" in br("ticket", "--fields") and "zebra" not in br("ticket", "--fields").replace("ZEBRA", ""))
check("ticket shows revisions in --list", "ticket.md rev" in br("ticket", "--list"))
check("empty noun is reported", "nothing recorded" in br("reviews", "--list"))
check("bad id is reported", "kdb: no entry #99" in br("comments", "99"))
check("no session ticket and no --ticket = clear error", "no ticket bound" in kdb("browse", "comments", env=ENV)[1])
at = br("attachments", "--list")
check("attachments: only files WITH context by default", "img.context" not in at and "assets/img.png" in at and "data.json" not in at and "no context text (not needed)" in at, at)
check("attachments --files lists every registered file", "data.json" in br("attachments", "--files", "--list"))
check("attachment <#> shows the context text", "walrus dashboard" in br("attachments", "1"))
check("browsing another (legacy) ticket is read-only and does not adopt it", "legacy files" in br("ticket", "--ticket", "AIBL-2") and ticket_row_migrated("AIBL-2") is False)

print("-- backup")
o = out("backup")
tars = sorted(BK.glob("aix-kdb-*.tar.gz"))
names = tarfile.open(tars[-1]).getnames()
check("backup contains the DB", "knowledge.db" in names, str(names[:6]))
check("recent backup is skipped", "skipped" in out("backup", "--max-age-hours", "24"))

print("-- v1 -> v2 schema upgrade on a copy of the real index")
WS_ROOT = Path(__file__).resolve().parents[3]
real = WS_ROOT / ".agents" / "db" / "knowledge.db"
if real.exists():
    cp = Path("/tmp/kdb6b-v1copy/knowledge.db"); cp.parent.mkdir(exist_ok=True)
    shutil.copy(real, cp)
    c0 = sqlite3.connect(cp)
    has_name = "name" in [r[1] for r in c0.execute("pragma table_info(docs)")]
    n0 = c0.execute("select count(*) from docs").fetchone()[0]; c0.close()
    env2 = dict(os.environ, AIX_ROOT=str(WS_ROOT), AIX_KDB=str(cp), AIX_KDB_DIR="/tmp/kdb6b-v1copy", AIX_KDB_BACKUPS=str(BK))
    o = out("stats", env=env2)
    c1 = sqlite3.connect(cp)
    nn = c1.execute("select count(*) from docs where name is null").fetchone()[0]; n1 = c1.execute("select count(*) from docs").fetchone()[0]
    check("schema upgraded additively", "name" in [r[1] for r in c1.execute("pragma table_info(docs)")] and nn == 0 and n1 == n0, f"{has_name} {nn} {n0} {n1}")
    check("search still works on the upgraded copy", "result" in out("search", "benefit_category", "--limit", "1", env=env2))
    c1.close()
# --- record type: a release is not a ticket
w(f"{T}/REL-20261201/ticket.md", "# Release 2026-12-01\n\n## Fields\n\n- **Code:** REL-20261201\n- **Status:** release\n")
check("ensure --type release", "ADOPTED" in out("ensure", "REL-20261201", "--type", "release"))
c = sqlite3.connect(ROOT / ".agents/db/knowledge.db")
types = dict(c.execute("select code, type from tickets where migrated_at is not null").fetchall()); c.close()
check("release stored with type release, ticket with type ticket", types.get("REL-20261201") == "release" and types.get("AIBL-1") == "ticket", str(types))
check("list defaults to tickets only", "REL-20261201" not in out("list", "--no-refresh") and "AIBL-1" in out("list", "--no-refresh"))
check("list --type release shows only releases", "REL-20261201" in out("list", "--type", "release", "--no-refresh") and "AIBL-1 " not in out("list", "--type", "release", "--no-refresh"))
print("FAILURES:", bad)
sys.exit(1 if bad else 0)
