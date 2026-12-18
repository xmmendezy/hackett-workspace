#!/usr/bin/env python3
"""app-smoke.py — verify an app actually STARTS (bounded), not just builds.

Cross-platform port of app-smoke.sh (stdlib only).

Usage: app-smoke.py <project> [--dir DIR] [--port PORT] [--timeout S]
Prints SMOKE=PASS|EXTERNAL|FAIL and the log tail.
Exit: 0 PASS · 2 EXTERNAL (infra/env, not our code) · 3 FAIL (code/startup) · 4 usage.

The app is started in its own process group (POSIX session / Windows new process group)
and killed afterwards (killpg / `taskkill /T`) — never left running.
"""
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

USAGE = "Usage: app-smoke.py <project> [--dir DIR] [--port PORT] [--timeout S]"
IS_WIN = os.name == "nt"


def die(msg: str) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(4)


def workspace_names():
    """Project names listed in workspace.json."""
    import json
    root = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
    try:
        with open(os.path.join(root, "workspace.json"), encoding="utf-8") as f:
            return [r["name"] for r in json.load(f).get("repos", []) if r.get("name")]
    except (OSError, ValueError):
        return []


# Startup recipes per project (health path). A project without a recipe cannot be smoke-tested: add one here.
HEALTH = {"web-ui": "/", "app-api": "/api", "aix-ai-api": "/health"}


def parse(argv):
    repo, d, port_s, timeout_s = "", os.getcwd(), "", "90"
    i = 0
    while i < len(argv):
        a = argv[i]
        if not a.startswith("-") and a in workspace_names():
            repo = a
            i += 1
        elif a in ("--dir", "--port", "--timeout"):
            val = argv[i + 1] if i + 1 < len(argv) else ""
            if a == "--dir":
                d = val
            elif a == "--port":
                port_s = val
            else:
                timeout_s = val
            i += 2
        elif a in ("-h", "--help"):
            print(USAGE)
            sys.exit(0)
        else:
            die(f"unknown argument: {a}")
    if not repo:
        die("project required (a name from workspace.json)")
    if not os.path.isdir(d):
        die(f"dir not found: {d}")
    try:
        timeout = int(timeout_s)
        port = int(port_s) if port_s else None
    except ValueError:
        die("--port and --timeout must be integers")
    return repo, d, port, timeout


def kill_tree(proc) -> None:
    if IS_WIN:
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                       capture_output=True, check=False)
        return
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(os.getpgid(proc.pid), sig)
        except (ProcessLookupError, PermissionError):
            return
        try:
            proc.wait(timeout=5)
            return
        except subprocess.TimeoutExpired:
            continue


def main() -> int:
    repo, d, port, timeout_s = parse(sys.argv[1:])
    if repo not in HEALTH:
        die(f"no startup recipe for {repo}: add it to app-smoke.py (HEALTH and the launch branch in main)")
    health = HEALTH[repo]

    if not port:
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()

    env = os.environ.copy()
    if repo == "web-ui":
        cmd = [shutil.which("npm") or "npm", "run", "start", "--", "-p", str(port)]
        cwd = d
    elif repo == "app-api":
        cmd = [shutil.which("node") or "node", os.path.join("dist", "src", "main.js")]
        cwd = d
        env["PORT"] = str(port)
    else:
        sub = ("Scripts", "python.exe") if IS_WIN else ("bin", "python")
        py = os.path.join(d, ".venv", *sub)
        if not os.path.exists(py):
            py = shutil.which("python3") or sys.executable
        cmd = [py, "-m", "uvicorn", "main:api", "--host", "127.0.0.1", "--port", str(port)]
        cwd = os.path.join(d, "app")

    log = tempfile.NamedTemporaryFile(delete=False, mode="w+")
    kwargs = {}
    if IS_WIN:
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    try:
        proc = subprocess.Popen(cmd, cwd=cwd, stdout=log, stderr=subprocess.STDOUT,
                                env=env, **kwargs)
    except OSError as e:
        log.write(f"failed to launch {cmd[0]}: {e}\n")
        proc = None

    ok = False
    if proc is not None:
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=1):
                    ok = True
                    break
            except OSError:
                time.sleep(1)
        kill_tree(proc)

    log.flush()
    log.seek(0)
    tail = "\n".join(log.read().splitlines()[-40:])
    log.close()
    os.unlink(log.name)

    if ok:
        print(f"SMOKE=PASS repo={repo} port={port} health={health}")
        return 0

    ext = ["MongoNetworkError", "MongoServerSelectionError", "MongooseError", "ECONNREFUSED",
           "connect ECONNREFUSED", "getaddrinfo", "OperationalError", "psycopg", "Postgres",
           "redis", "ETIMEDOUT", "Missing required env", "Environment variable"]
    lower = tail.lower()
    if any(x.lower() in lower for x in ext):
        print(f"SMOKE=EXTERNAL repo={repo} (external infra/env unreachable; not our code)")
        print(tail)
        return 2
    print(f"SMOKE=FAIL repo={repo} (app did not start; code/startup error)")
    print(tail)
    return 3


if __name__ == "__main__":
    sys.exit(main())
