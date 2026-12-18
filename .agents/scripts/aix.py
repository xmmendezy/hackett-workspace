#!/usr/bin/env python3
"""aix — open a Claude Code session bound to ONE ticket (one session per ticket). Cross-platform (Linux/macOS/Windows).

  aix <CODE> [claude options...]     e.g.  aix AIBL-1234

* Always opens at the workspace root (the directory that contains `.agents/`).
* Exports AIX_TICKET=<CODE> (ticket-session, hooks and skills read it).
* Names the session after the ticket: resumes the newest one while its context is small (<= 150k tokens,
  AIX_RESUME_MAX_TOKENS), otherwise starts a fresh one (`claude -n <CODE>`): big sessions are what makes it
  expensive. `aix <CODE> --old` forces the resume. Closed/finished tickets simply stop being resumed.
* If `.agents/tickets/<CODE>/` does not exist, offers to start the /ticket-create skill.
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
    print("\n".join(__doc__.splitlines()[2:11]))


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

    if not os.path.isdir(os.path.join(".agents", "tickets", code)):
        print(f"aix: ticket folder .agents/tickets/{code} does not exist.")
        try:
            ans = input(f"Start a session that runs /ticket-create for {code}? [y/N] ")
        except (EOFError, KeyboardInterrupt):
            print()
            ans = ""
        if ans.strip().lower().startswith("y"):
            run_claude(claude, ["-n", code] + rest + [f"/ticket-create {code}"])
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
