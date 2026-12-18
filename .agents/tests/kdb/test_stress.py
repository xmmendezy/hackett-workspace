"""Regression test for the AIX workspace tooling (run: python3 -I .agents/tests/kdb/test_stress.py). Uses throwaway trees under /tmp."""
"""Stress test: many concurrent 'sessions' hammering one knowledge DB, plus kill -9 crash simulation."""
import json, os, random, shutil, signal, sqlite3, subprocess, sys, time
from pathlib import Path

K = str(Path(__file__).resolve().parents[2] / "scripts" / "kdb.py")
ROOT = Path("/tmp/kdbstress")
BK = ROOT / "backups"
ENV = dict(os.environ, AIX_ROOT=str(ROOT), AIX_KDB_BACKUPS=str(BK), AIX_KDB_NO_MARKER="1")
T = ".agents/tickets"
DURATION = 25
NW = 12


def kdb(*args, input=None, env=None):
    r = subprocess.run(["python3", "-I", K, *args], capture_output=True, text=True, input=input, env=env or ENV)
    return r.returncode, r.stdout + r.stderr


def worker(i):
    rnd = random.Random(i)
    ticket = f"AIBL-{i % 6 + 1}"
    env = dict(ENV, AIX_TICKET=ticket)
    log = open(ROOT / f"w{i}.log", "w")
    end = time.time() + DURATION
    k = 0

    def rec(**kw):
        log.write(json.dumps(kw) + "\n"); log.flush()

    while time.time() < end:
        k += 1
        op = rnd.random()
        if op < 0.30:
            name = f"comments/w{i}-{k}.md"
            rc, o = kdb("put", ticket, name, "--stdin", input=f"comment {i}-{k}\n", env=env)
            rec(op="put_own", rc=rc, ticket=ticket, name=name, out=o[:200])
        elif op < 0.50:
            for attempt in range(8):
                rc, o = kdb("rev", "AIBL-S", "plan.md", env=env)
                base = int(o.strip()) if rc == 0 else -1
                content = f"shared plan edited by w{i} step {k} attempt {attempt}\n"
                rc, o = kdb("put", "AIBL-S", "plan.md", "--stdin", "--base-rev", str(base), input=content, env=env)
                if rc == 6:
                    rec(op="conflict", i=i); continue
                rec(op="put_shared", rc=rc, content=content, out=o[:200]); break
        elif op < 0.60:
            content = f"last-writer-wins note from w{i} #{k}\n"
            rc, o = kdb("put", "AIBL-S", "notes.md", "--stdin", input=content, env=env)
            rec(op="put_lww", rc=rc, content=content, out=o[:200])
        elif op < 0.75:
            rc, o = kdb(*rnd.choice([("search", "comment"), ("browse", "comments", "--list"), ("browse", "plans"), ("list",)]), env=env)
            rec(op="read", rc=rc, tb="Traceback" in o, out=o[:200] if rc else "")
        elif op < 0.82:
            rc, o = kdb("sync-run", ticket, "pull", env=env)
            rec(op="sync", rc=rc, out=o[-200:] if rc else "")
        elif op < 0.92:
            code = f"LEG-{rnd.randint(1, 3)}"
            rc, o = kdb("ensure", code, env=env)
            rec(op="ensure", rc=rc, code=code, out=o[:160])
        else:
            lp = ROOT / T / "LEG-9" / "comments"; lp.mkdir(parents=True, exist_ok=True)
            (lp / f"w{i}-{k}.md").write_text(f"legacy file {i}-{k}\n")
            rc, o = kdb("search", "legacy", env=env)
            rec(op="legacy_search", rc=rc, tb="Traceback" in o, out=o[:200] if rc else "")


if len(sys.argv) > 2 and sys.argv[1] == "--worker":
    worker(int(sys.argv[2])); sys.exit(0)

shutil.rmtree(ROOT, ignore_errors=True)
for n in [f"AIBL-{x}" for x in range(1, 7)] + ["AIBL-S"] + [f"LEG-{x}" for x in (1, 2, 3)]:
    d = ROOT / T / n; d.mkdir(parents=True)
    (d / "ticket.md").write_text(f"# Ticket: {n}\n\n## Fields\n\n- **Status:** `in progress`\n\n## Summary\n\nStress {n}\n")
    (d / "plan.md").write_text("# Plan\ninitial\n"); (d / "notes.md").write_text("initial notes\n")
    (d / "comments").mkdir(); (d / "assets").mkdir(); (d / "assets" / "a.png").write_bytes(b"\x89PNG" * 100)
    (d / "sync.json").write_text('{"date_updated": "1"}')
(ROOT / ".agents/scripts").mkdir(parents=True, exist_ok=True)
(ROOT / ".agents/scripts/ticket-sync.py").write_text("""import os, random, sys
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
CODE = sys.argv[2]
t = os.path.join(ROOT, ".agents", "tickets", CODE)
os.makedirs(os.path.join(t, "comments"), exist_ok=True)
open(os.path.join(t, "comments", "sync-%d-%d.md" % (random.randint(0, 32767), random.randint(0, 32767))), "w").write("pulled\\n")
open(os.path.join(t, "sync.json"), "w").write('{"date_updated": "%d"}' % random.randint(0, 32767))
print("PULLED", CODE)
""")
for n in [f"AIBL-{x}" for x in range(1, 7)] + ["AIBL-S"]:
    rc, o = kdb("ensure", n); assert rc == 0, o
print(f"setup done; {NW} workers for {DURATION}s ...")

procs = [subprocess.Popen([sys.executable, __file__, "--worker", str(i)]) for i in range(NW)]
# crash simulation in parallel: kill -9 a big adoption at random moments, repeatedly
big = ROOT / T / "BIG-1"; (big / "comments").mkdir(parents=True)
(big / "ticket.md").write_text("# Ticket: BIG\n\n## Summary\n\nbig\n")
for j in range(400):
    (big / "comments" / f"c{j:04}.md").write_text(("filler line %d\n" % j) * 400)
kills = 0
for attempt in range(12):
    p = subprocess.Popen(["python3", "-I", K, "ensure", "BIG-1"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=ENV)
    time.sleep(random.uniform(0.02, 0.35))
    if p.poll() is None:
        p.send_signal(signal.SIGKILL); kills += 1
    p.wait()
for p in procs:
    p.wait()

bad = 0
def check(name, cond, extra=""):
    global bad
    bad += not cond
    print(("OK   " if cond else "FAIL ") + name + (f"  [{str(extra)[:400]}]" if not cond and extra else ""))

recs = []
for i in range(NW):
    recs += [json.loads(l) for l in open(ROOT / f"w{i}.log")]
ops = {}
for r in recs:
    ops[r["op"]] = ops.get(r["op"], 0) + 1
print("operations:", ops, "| kill -9 on adoption:", kills)
errs = [r for r in recs if r.get("rc") not in (0, None) and r["op"] not in ("conflict",)]
check("no operation failed (no 'database is locked', no traceback)", not errs, errs[:3])
check("no read returned a traceback", not any(r.get("tb") for r in recs))

rc, o = kdb("doctor"); check("doctor ok after the stress", rc == 0, o)
db = sqlite3.connect(ROOT / ".agents/db/knowledge.db")
own = [r for r in recs if r["op"] == "put_own" and r["rc"] == 0]
missing = [r for r in own if not db.execute("select 1 from docs where ticket=? and name=?", (r["ticket"], r["name"])).fetchone()]
check(f"every acknowledged comment write is in the DB ({len(own)})", not missing, missing[:2])

shared = [r for r in recs if r["op"] == "put_shared" and r["rc"] == 0]
revs = [x[0] for x in db.execute("select r.rev from revisions r join docs d on d.id=r.doc_id where d.ticket='AIBL-S' and d.name='plan.md' order by r.rev")]
conflicts = sum(1 for r in recs if r["op"] == "conflict")
check("shared plan: revisions contiguous 1..N", revs == list(range(1, len(revs) + 1)), revs[:20])
check(f"shared plan: exactly one revision per successful write ({len(shared)} writes, {conflicts} conflicts refused)", len(revs) == len(shared) + 1, f"{len(revs)} vs {len(shared)}+1")
bodies = {x[0] for x in db.execute("select r.body from revisions r join docs d on d.id=r.doc_id where d.ticket='AIBL-S' and d.name='plan.md'")}
check("shared plan: NO acknowledged write was lost (all texts are in the history)", all(r["content"] in bodies for r in shared))

lww = [r for r in recs if r["op"] == "put_lww" and r["rc"] == 0 and "unchanged" not in r["out"]]
bodies = {x[0] for x in db.execute("select r.body from revisions r join docs d on d.id=r.doc_id where d.ticket='AIBL-S' and d.name='notes.md'")}
check(f"last-writer-wins doc: every overwritten text is still in the history ({len(lww)})", all(r["content"] in bodies for r in lww))

st = {r[0]: r[1] for r in db.execute("select code, migrated_at is not null from tickets")}
check("concurrent adoptions of the same ticket ended consistent", all(st.get(f"LEG-{x}") in (0, 1) for x in (1, 2, 3)))
for x in (1, 2, 3):
    if st.get(f"LEG-{x}"):
        n = db.execute("select count(*) from docs where ticket=? and source='db'", (f"LEG-{x}",)).fetchone()[0]
        d = db.execute("select count(*) from docs where ticket=? and source='legacy-md'", (f"LEG-{x}",)).fetchone()[0]
        check(f"LEG-{x}: adopted exactly once (no duplicates, no legacy leftovers)", n == 3 and d == 0, (n, d))
big_state = db.execute("select migrated_at is not null from tickets where code='BIG-1'").fetchone()
nb = db.execute("select count(*) from docs where ticket='BIG-1' and source='db'").fetchone()[0]
nl = db.execute("select count(*) from docs where ticket='BIG-1' and source='legacy-md'").fetchone()[0]
check("kill -9 mid-adoption: ticket is either fully adopted or not at all (never half)", (big_state and big_state[0] and nb == 401 and nl == 0) or (not (big_state and big_state[0]) and nb == 0), (big_state, nb, nl))
rc, o = kdb("ensure", "BIG-1"); check("a killed adoption can simply be run again", rc == 0 and ("ADOPTED" in o or "READY" in o), o)
rc, o = kdb("doctor"); check("doctor ok after kill -9 + retry", rc == 0, o)
print("backups made:", len(list(BK.glob("aix-kdb-*.tar.gz"))))
print("FAILURES:", bad)
sys.exit(1 if bad else 0)
