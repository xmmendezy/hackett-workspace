import json, os, re, shutil, subprocess, sys, time
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "scripts"
ROOT = Path("/tmp/aixtest"); HOME = Path("/tmp/aixtest-home"); BIN = Path("/tmp/aixtest-bin")
for d in (ROOT, HOME, BIN):
    shutil.rmtree(d, ignore_errors=True)
(ROOT / ".agents/scripts").mkdir(parents=True); BIN.mkdir()
for f in ("aix.py", "kdb.py"):
    shutil.copy(SRC / f, ROOT / ".agents/scripts" / f)
(ROOT / "seed.md").write_text("# Ticket: AIBL-1\n\n## Summary\n\nx\n")
KENV = dict(os.environ, AIX_ROOT=str(ROOT), AIX_KDB_BACKUPS=str(ROOT / "bk"))
def kdb(*a):
    return subprocess.run([sys.executable, "-I", str(ROOT / ".agents/scripts/kdb.py"), *a], capture_output=True, text=True, env=KENV)
kdb("create", "AIBL-1", "--file", str(ROOT / "seed.md"))
kdb("create", "AIBL-5", "--file", str(ROOT / "seed.md")); kdb("close", "AIBL-5")
(BIN / "claude").write_text('#!/usr/bin/env bash\necho "FAKE-CLAUDE args=[$*] AIX_TICKET=${AIX_TICKET:-}"\n'); (BIN / "claude").chmod(0o755)
proj = HOME / ".claude/projects" / re.sub(r"[^A-Za-z0-9]", "-", str(ROOT)); proj.mkdir(parents=True)
bad = 0


def transcript(uuid, ctx, age, title="AIBL-1"):
    f = proj / f"{uuid}.jsonl"
    C = dict(separators=(",", ":"))   # Claude Code writes compact JSON
    lines = [json.dumps({"type": "custom-title", "customTitle": title, "sessionId": uuid}, **C),
             json.dumps({"type": "assistant", "message": {"usage": {"input_tokens": 5, "cache_read_input_tokens": ctx - 105, "cache_creation_input_tokens": 100, "output_tokens": 9}}}, **C)]
    f.write_text("\n".join(lines) + "\n")
    t = time.time() - age; os.utime(f, (t, t))


def aix(*args, env=None):
    e = dict(os.environ, HOME=str(HOME), PATH=f"{BIN}:{os.environ['PATH']}", AIX_KDB_BACKUPS=str(ROOT / "bk")); e.update(env or {})
    r = subprocess.run([sys.executable, str(ROOT / ".agents/scripts/aix.py"), *args], capture_output=True, text=True, env=e)
    return r.stdout.strip() + (("\n" + r.stderr.strip()) if r.stderr.strip() else "")


def check(name, cond, extra=""):
    global bad
    bad += not cond
    print(("OK   " if cond else "FAIL ") + name + (f"  [{extra[:300]}]" if not cond else ""))


o = aix("AIBL-1"); check("no previous session -> new named session", "args=[-n AIBL-1]" in o, o)
transcript("aaaa-small", 80_000, 3600)
o = aix("AIBL-1"); check("small previous session (80k) -> resumed BY ID", "args=[--resume aaaa-small]" in o and "fresh" not in o, o)
transcript("bbbb-big", 400_000, 60)
o = aix("AIBL-1"); check("newest session is big (400k) -> fresh session + explanation", "args=[-n AIBL-1]" in o and "400k tokens" in o and "--old" in o, o)
o = aix("AIBL-1", "--old"); check("--old forces resuming the big one", "args=[--resume bbbb-big]" in o and "--old" not in o.split("args=")[1], o)
o = aix("aibl-1", "--effort", "low"); check("extra claude options pass through (fresh case)", "args=[-n AIBL-1 --effort low]" in o, o)
o = aix("AIBL-1", env={"AIX_RESUME_MAX_TOKENS": "500000"}); check("threshold is configurable", "args=[--resume bbbb-big]" in o, o)
transcript("cccc-new-small", 20_000, 5)
o = aix("AIBL-1"); check("a newer small session wins over older big ones", "args=[--resume cccc-new-small]" in o, o)
transcript("dddd-other", 10_000, 1, title="AIBL-2")
o = aix("AIBL-1"); check("sessions of other tickets are ignored", "cccc-new-small" in o, o)
o = aix("AIBL-1"); check("AIX_TICKET exported", "AIX_TICKET=AIBL-1" in o)
(proj / "broken.jsonl").write_text('{"customTitle":"AIBL-1"}\nnot json\n'); os.utime(proj / "broken.jsonl", (time.time(), time.time()))
o = aix("AIBL-1"); check("a transcript without usage data does not crash (treated as small)", "args=[--resume broken]" in o, o)
o = aix("AIBL-1", "--fake"); check("--fake on a real existing ticket is refused", "real ticket" in o and "FAKE-CLAUDE" not in o, o)
print("FAILURES:", bad)
sys.exit(1 if bad else 0)
