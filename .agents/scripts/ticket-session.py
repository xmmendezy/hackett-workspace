#!/usr/bin/env python3
"""ticket-session.py — per-ticket session memory at .agents/tickets/<CODE>/.session.

One agent = one ticket for its whole life. The marker binds a session (identified
by the process id + process start-time, which survives PID reuse) to its ticket.

  get            -> print the <CODE> this session is bound to (or nothing)
  set <CODE>     -> bind this session to <CODE>
  clear <CODE>   -> remove the binding

AIX_TICKET overrides (retake a ticket in a fresh session).

Start-time identity: Linux reads /proc/<pid>/stat (identical to the .sh marker format);
macOS falls back to `ps -o lstart=`; Windows (or any failure) degrades to the bare PID.
"""
import os
import subprocess
import sys

ROOT = os.environ.get("AIX_ROOT") or os.path.abspath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
)
TICKETS = os.path.join(ROOT, ".agents", "tickets")


def start_time(pid: str) -> str:
    # Linux: field 22 of /proc/<pid>/stat (parsed after the last ')' so a comm with spaces is safe).
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as f:
            data = f.read()
        return data[data.rindex(")") + 1:].split()[19]
    except (OSError, ValueError, IndexError):
        pass
    # macOS / other POSIX without /proc.
    if os.name == "posix":
        try:
            out = subprocess.run(["ps", "-o", "lstart=", "-p", pid], capture_output=True,
                                 text=True, timeout=5).stdout.strip()
            return "_".join(out.split())
        except (OSError, subprocess.SubprocessError):
            pass
    return ""  # Windows or failure: PID-only identity (no PID-reuse protection).


def me() -> str:
    pid = os.environ.get("AIX_RUN_PID") or str(os.getpid())
    return f"{pid} {start_time(pid)}"


def main(argv) -> int:
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "get":
        t = os.environ.get("AIX_TICKET", "")
        if t and os.path.isdir(os.path.join(TICKETS, t)):
            print(t)
            return 0
        mine = me()
        try:
            names = sorted(os.listdir(TICKETS))
        except OSError:
            return 0
        for name in names:
            try:
                with open(os.path.join(TICKETS, name, ".session"), encoding="utf-8") as f:
                    if f.read().rstrip("\n") == mine:
                        print(name)
                        return 0
            except OSError:
                continue
        return 0
    if cmd in ("set", "clear"):
        if len(argv) < 3 or not argv[2]:
            print(f"usage: ticket-session.py {cmd} <CODE>", file=sys.stderr)
            return 1
        code = argv[2]
        if cmd == "set":
            if not os.path.isdir(os.path.join(TICKETS, code)):
                print(f"ticket-session.py: no such ticket: {code}", file=sys.stderr)
                return 1
            mine = me()
            with open(os.path.join(TICKETS, code, ".session"), "w", encoding="utf-8") as f:
                f.write(mine + "\n")
            print(f"bound {code} to session {mine}")
        else:
            try:
                os.remove(os.path.join(TICKETS, code, ".session"))
            except OSError:
                pass
            print(f"cleared {code}")
        return 0
    print("usage: ticket-session.py {get|set <CODE>|clear <CODE>}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
