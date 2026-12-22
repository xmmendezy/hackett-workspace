#!/usr/bin/env python3
"""aix — open a Claude Code session bound to ONE ticket (one session per ticket). Cross-platform (Linux/macOS/Windows).

  aix <CODE> [claude options...]     e.g.  aix AIBL-1234
  aix <CODE> --fake                  create a FAKE ticket (local only, never ClickUp); <CODE> must not be a real ticket

* Always opens at the workspace root (the directory that contains `.agents/`).
* Exports AIX_TICKET=<CODE> (ticket-session, hooks and skills read it).
* Names the session after the ticket: resumes the newest one while its context is small (<= 150k tokens,
  AIX_RESUME_MAX_TOKENS), otherwise starts a fresh one (`claude -n <CODE>`): big sessions are what makes it
  expensive. `aix <CODE> --old` forces the resume. Closed/finished tickets simply stop being resumed.
* The ticket's state comes from the DB (never from folders): unknown -> offers /ticket-create; closed -> offers to
  recover it (/ticket-create reopens it).
* NEVER passes --model: that flag overrides a skill's own `model:`.

Entry points: `aix` (sh: Linux/macOS) and `aix.ps1` (Windows) at the workspace root; both just call this file.
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", ".."))
CODE_RE = re.compile(r"^[A-Z][A-Z0-9]{1,9}-[0-9]+$")


def usage():
    print("\n".join(__doc__.splitlines()[2:12]))


def run_claude(claude, args):
    if os.name == "nt":
        sys.exit(subprocess.call([claude] + args))
    os.execvp(claude, [claude] + args)


def pick_session(code, limit):
    proj = os.path.join(os.path.expanduser("~"), ".claude", "projects", re.sub(r"[^A-Za-z0-9]", "-", ROOT))
    if not os.path.isdir(proj):
        return "none", "", 0
    best = None
    needle = f'"customTitle":"{code}"'
    for f in glob.glob(os.path.join(proj, "*.jsonl")):
        try:
            text = open(f, errors="replace", encoding="utf-8").read()
        except OSError:
            continue
        if needle in text and (best is None or os.path.getmtime(f) > best[0]):
            best = (os.path.getmtime(f), f, text)
    if not best:
        return "none", "", 0
    ctx = 0
    for line in reversed(best[2].splitlines()):
        if '"usage"' not in line:
            continue
        try:
            r = json.loads(line)
            u = r["message"]["usage"]
            if r.get("type") != "assistant":
                continue
        except Exception:
            continue
        ctx = sum((u.get(k, 0) or 0) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
        break
    sid = os.path.basename(best[1])[:-6]
    return ("resume" if ctx <= limit else "fresh"), sid, ctx


def main():
    argv = sys.argv[1:]
    if not argv:
        usage(); return 2
    if argv[0] in ("-h", "--help"):
        usage(); return 0
    code, rest = argv[0].upper(), argv[1:]
    if not CODE_RE.match(code):
        print(f"aix: '{code}' is not a ticket code (expected e.g. AIBL-1234)", file=sys.stderr)
        return 2
    claude = shutil.which("claude")
    if not claude:
        print("aix: 'claude' not found in PATH", file=sys.stderr)
        return 1
    os.chdir(ROOT)
    os.environ["AIX_TICKET"] = code

    fake = "--fake" in rest
    rest = [a for a in rest if a != "--fake"]
    kdb = os.path.join(ROOT, ".agents", "scripts", "kdb.py")
    r = subprocess.run([sys.executable, "-I", kdb, "state", code], capture_output=True, text=True)
    state = r.stdout.split()
    if r.returncode != 0 or not state:
        print(f"aix: could not read the ticket database: {(r.stderr or r.stdout).strip()[:300]}", file=sys.stderr)
        return 1
    if fake and state[0] != "none" and "fake" not in state:
        print(f"aix: {code} is a real ticket: --fake needs a code that is not real.", file=sys.stderr)
        return 2
    if fake and state[0] == "none":
        chk = subprocess.run([sys.executable, "-I", kdb, "fake-check", code], capture_output=True, text=True)
        if chk.returncode != 0:
            print("aix: " + (chk.stderr.strip() or chk.stdout.strip()), file=sys.stderr)
            return 2
    if state[0] == "none" or state[0] == "closed":
        if state[0] == "none":
            what, skill = (f"{code} does not exist yet. Create it as a FAKE ticket (local only)?", f"/ticket-create {code} --fake") \
                if fake else (f"{code} does not exist yet. Start a session that runs /ticket-create?", f"/ticket-create {code}")
        else:
            what, skill = f"{code} is closed (archived). Recover it?", f"/ticket-create {code}"
        try:
            ans = input(f"aix: {what} [y/N] ")
        except (EOFError, KeyboardInterrupt):
            print()
            ans = ""
        if ans.strip().lower().startswith("y"):
            run_claude(claude, ["-n", code] + rest + [skill])
        return 1

    force_old = "--old" in rest
    args = [a for a in rest if a != "--old"]
    limit = int(os.environ.get("AIX_RESUME_MAX_TOKENS", "150000"))
    kind, sid, ctx = pick_session(code, limit)
    if kind == "resume" or (kind == "fresh" and force_old):
        run_claude(claude, ["--resume", sid] + args)
    if kind == "fresh":
        print(f"aix: the previous session of {code} holds ~{ctx // 1000}k tokens of context; starting a fresh one so "
              "every message stays cheap", file=sys.stderr)
        print(f"     (the ticket is in the DB, nothing is lost; `aix {code} --old` resumes the old one anyway)",
              file=sys.stderr)
    run_claude(claude, ["-n", code] + args)


if __name__ == "__main__":
    sys.exit(main())
