#!/usr/bin/env python3
"""workspace.py — single source of truth for the workspace's projects and its readiness (cross-platform, stdlib only).

Subcommands (all print JSON on stdout; run from anywhere):
  list [--present|--available]   projects of workspace.json with their state on THIS machine
  doctor [--refresh]             readiness: tools, credentials, projects; writes workspace.local.json
  register <name>                record a freshly cloned project (and hide it from the workspace git status)
  note <key> <value>             save a discovery of this machine (right binary, package manager, routes that worked,
                                 errors) under "discoveries" in workspace.local.json; value is JSON or plain text
  identity set <username> <email> <name>   save who the developer is (the agent reads it from the IOP MCP `whoami`)
  identity get                   print the saved identity
  identity apply [project...]    write user.name / user.email into each present project's LOCAL git config (and the
                                 workspace repo's); NEVER --global/--system
  notes                          print the saved discoveries (hand them to the maintainer; skills are never rewritten)

Files
  workspace.json        tracked. The list of projects that CAN be added. Per project: name, path, remote, branch and
                        optional "requires" (tools the project needs: node, pnpm, uv, ...). Extra keys are harmless.
  workspace.local.json  git-ignored, per machine. Memory only: which projects were added, tool versions, the last
                        doctor result. The FILESYSTEM is the authority: every read re-validates each project with a stat
                        (folder + .git), so a stale file never makes a skill act on something that is not there.

Project state: present (folder + .git) | missing (recorded, folder gone) | unregistered (folder + .git, not recorded)
               | available (not cloned). "Present" = present + unregistered (a hand-made clone is still a project).
The doctor caches ONLY the slow network check (ClickUp auth) for 24 h; everything cheap is re-checked every time.
"""
import json
import os
import platform
import shutil
import subprocess
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
WS_JSON = os.path.join(ROOT, "workspace.json")
LOCAL = os.path.join(ROOT, "workspace.local.json")
PAT_FILE = os.path.join(os.path.expanduser("~"), ".config", "azure", "pat")
TTL = 24 * 3600
FORMAT = 1
OS_NAME = {"linux": "linux", "darwin": "macos", "win32": "windows"}.get(sys.platform, sys.platform)


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_local(data):
    data["version"] = FORMAT
    tmp = LOCAL + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(tmp, LOCAL)


def load_local():
    d = load_json(LOCAL, {})
    return d if isinstance(d, dict) else {}


def run(cmd, timeout=15):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except (OSError, subprocess.SubprocessError):
        return 127, ""


# --- projects ---------------------------------------------------------------------------------------------------------
def projects():
    ws = load_json(WS_JSON, {})
    local = load_local().get("projects", {})
    out = []
    for r in ws.get("repos", []):
        name = r.get("name")
        path = os.path.join(ROOT, r.get("path") or name)
        has_dir = os.path.isdir(path)
        has_git = os.path.exists(os.path.join(path, ".git"))
        recorded = name in local
        if has_dir and has_git:
            state = "present" if recorded else "unregistered"
        else:
            state = "missing" if recorded else "available"
        out.append({"name": name, "path": r.get("path") or name, "remote": r.get("remote"),
                    "branch": r.get("branch", "dev"), "requires": r.get("requires", []), "state": state,
                    "added_at": (local.get(name) or {}).get("added_at")})
    return out


def is_present(p):
    return p["state"] in ("present", "unregistered")


def cmd_list(args):
    ps = projects()
    if "--present" in args:
        ps = [p for p in ps if is_present(p)]
    elif "--available" in args:
        ps = [p for p in ps if not is_present(p)]
    print(json.dumps({"projects": ps}, indent=2))
    return 0


def exclude_locally(path):
    """Hide the project folder from THIS workspace repo's git status without touching the tracked .gitignore."""
    info = os.path.join(ROOT, ".git", "info")
    if not os.path.isdir(os.path.join(ROOT, ".git")):
        return
    os.makedirs(info, exist_ok=True)
    f = os.path.join(info, "exclude")
    line = "/" + path.strip("/") + "/"
    try:
        cur = open(f, encoding="utf-8").read().splitlines()
    except OSError:
        cur = []
    gi = ""
    try:
        gi = open(os.path.join(ROOT, ".gitignore"), encoding="utf-8").read()
    except OSError:
        pass
    if line in cur or line in gi.splitlines():
        return
    with open(f, "a", encoding="utf-8") as fh:
        fh.write(("" if not cur or cur[-1] == "" else "\n") + line + "\n")


def cmd_register(args):
    if not args:
        print(json.dumps({"ok": False, "error": "usage: workspace.py register <name>"}))
        return 2
    match = [p for p in projects() if p["name"] == args[0]]
    if not match:
        print(json.dumps({"ok": False, "error": f"unknown project {args[0]}"}))
        return 2
    p = match[0]
    if not os.path.exists(os.path.join(ROOT, p["path"], ".git")):
        print(json.dumps({"ok": False, "error": f"{p['path']} is not a git repository"}))
        return 3
    local = load_local()
    local.setdefault("projects", {})[p["name"]] = {"added_at": p["added_at"] or now(), "path": p["path"],
                                                   "branch": p["branch"]}
    save_local(local)
    exclude_locally(p["path"])
    print(json.dumps({"ok": True, "registered": p["name"]}))
    return 0


def cmd_note(args):
    if len(args) < 2:
        print(json.dumps({"ok": False, "error": "usage: workspace.py note <key> <value>"}))
        return 2
    try:
        value = json.loads(args[1])
    except ValueError:
        value = args[1]
    local = load_local()
    local.setdefault("discoveries", {})[args[0]] = {"value": value, "at": now(), "os": OS_NAME}
    save_local(local)
    print(json.dumps({"ok": True, "noted": args[0]}))
    return 0


def cmd_notes(args):
    print(json.dumps({"os": OS_NAME, "discoveries": load_local().get("discoveries", {})}, indent=2))
    return 0


# --- identity (from IOP whoami; git identity is always LOCAL to each repo, never global) -------------------------------
def cmd_identity(args):
    local = load_local()
    sub = args[0] if args else "get"
    if sub == "set":
        if len(args) < 4:
            print(json.dumps({"ok": False, "error": "usage: workspace.py identity set <username> <email> <name>"}))
            return 2
        local["identity"] = {"username": args[1], "email": args[2], "name": " ".join(args[3:]), "at": now()}
        save_local(local)
        print(json.dumps({"ok": True, "identity": local["identity"]}))
        return 0
    ident = local.get("identity")
    if sub == "get":
        print(json.dumps({"ok": bool(ident), "identity": ident}))
        return 0 if ident else 4
    if sub == "apply":
        if not ident:
            print(json.dumps({"ok": False, "error": "no identity saved: call the IOP MCP whoami and run `identity set` first"}))
            return 4
        wanted = args[1:]
        targets = [("(workspace root)", ROOT)] if not wanted else []
        for p in projects():
            if is_present(p) and (not wanted or p["name"] in wanted):
                targets.append((p["name"], os.path.join(ROOT, p["path"])))
        done = {}
        for name, path in targets:
            if not os.path.exists(os.path.join(path, ".git")):
                continue
            ok = True
            for key, val in (("user.name", ident["name"]), ("user.email", ident["email"])):
                rc, _ = run(["git", "-C", path, "config", "--local", key, val])
                ok = ok and rc == 0
            done[name] = ok
        print(json.dumps({"ok": all(done.values()), "applied": done}))
        return 0 if all(done.values()) else 3
    print(json.dumps({"ok": False, "error": "usage: workspace.py identity set|get|apply"}))
    return 2


# --- doctor -----------------------------------------------------------------------------------------------------------
def first_line(text):
    for line in text.splitlines():
        if line.strip():
            return line.strip()[:120]
    return ""


def find_tool(name):
    p = shutil.which(name)
    if p:
        return p, True
    home = os.path.expanduser("~")
    extra = [os.path.join(home, ".cargo", "bin"), os.path.join(home, ".local", "bin"), "/opt/homebrew/bin",
             "/usr/local/bin", os.path.join(home, ".volta", "bin"), os.path.join(home, ".local", "share", "fnm")]
    exts = ["", ".exe", ".cmd"] if os.name == "nt" else [""]
    for d in extra:
        for e in exts:
            c = os.path.join(d, name + e)
            if os.path.isfile(c) and os.access(c, os.X_OK):
                return c, False  # installed but not on PATH
    return None, False


def python_check():
    ver = ".".join(map(str, sys.version_info[:3]))
    ok_ver = sys.version_info >= (3, 9)
    fts = True
    try:
        import sqlite3
        sqlite3.connect(":memory:").execute("create virtual table t using fts5(x, tokenize='trigram')")
    except Exception:
        fts = False
    state = "ok" if ok_ver and fts else "too_old"
    return {"state": state, "version": ver, "detail": "" if state == "ok" else
            ("needs Python >= 3.9" if not ok_ver else "SQLite without FTS5 trigram (needs SQLite >= 3.34)")}


def tool_check(name, version_args=("--version",)):
    path, on_path = find_tool(name)
    if not path:
        return {"state": "missing", "version": ""}
    if not on_path:
        return {"state": "not_on_path", "version": "", "path": path}
    rc, out = run([path, *version_args])
    return {"state": "ok", "version": first_line(out) if rc == 0 else ""}


# name, required, version args. "required" = the workspace cannot do its job without it.
TOOLS = [("node", True, ("--version",)), ("npm", True, ("--version",)), ("clickup-cli", True, ("--version",)),
         ("rtk", False, ("--version",)), ("ffmpeg", False, ("-version",)), ("jq", False, ("--version",)),
         ("curl", False, ("--version",)), ("fnm", False, ("--version",))]
FIX_TOOL = {"node": "install-node", "npm": "install-node", "clickup-cli": "install-clickup-cli"}


def pat_status():
    if not os.path.isfile(PAT_FILE):
        return {"state": "missing"}
    if os.name != "nt" and (os.stat(PAT_FILE).st_mode & 0o077):
        return {"state": "loose_mode"}
    return {"state": "ok"}


def clickup_auth(local, refresh, tool_ok):
    cache = (local.get("doctor") or {}).get("clickup_auth") or {}
    fresh = (not refresh and cache.get("os") == OS_NAME and cache.get("ok") is True
             and time.time() - cache.get("ts", 0) < TTL)
    if fresh:
        return {"state": "ok", "cached": True, "checked_at": cache.get("at")}
    if not tool_ok:
        return {"state": "unknown"}
    rc, out = run(["clickup-cli", "auth", "whoami"], timeout=30)
    ok = rc == 0
    return {"state": "ok" if ok else "not_logged_in", "cached": False, "checked_at": now(),
            "_cache": {"ok": ok, "ts": time.time(), "at": now(), "os": OS_NAME}}


def cmd_doctor(args):
    refresh = "--refresh" in args
    local = load_local()
    problems = []

    def problem(pid, severity, what, fix):
        problems.append({"id": pid, "severity": severity, "what": what, "fix": fix})

    tools = {"python": python_check()}
    if tools["python"]["state"] != "ok":
        problem("python", "required", "Python: " + tools["python"]["detail"], "install-python")
    for name, req, vargs in TOOLS:
        t = tool_check(name, vargs)
        tools[name] = t
        if t["state"] != "ok":
            what = f"{name} is " + ("installed but not on PATH" if t["state"] == "not_on_path" else "missing")
            problem(name, "required" if req else "optional", what,
                    "path-hint" if t["state"] == "not_on_path" else FIX_TOOL.get(name, "install-" + name))

    creds = {"azure_pat": pat_status()}
    if creds["azure_pat"]["state"] == "missing":
        problem("azure-pat", "required", "Azure PAT file ~/.config/azure/pat is missing", "user-azure-pat")
    elif creds["azure_pat"]["state"] == "loose_mode":
        problem("azure-pat-mode", "required", "Azure PAT file permissions are looser than 600", "chmod-pat")
    ca = clickup_auth(local, refresh, tools["clickup-cli"]["state"] == "ok")
    cache = ca.pop("_cache", None)
    creds["clickup"] = ca
    if ca["state"] == "not_logged_in":
        problem("clickup-auth", "required", "clickup-cli is not logged in", "user-clickup-setup")

    ident = local.get("identity")
    if not ident:
        problem("identity", "optional", "developer identity is not saved (git user.name/email, IOP username)", "set-identity")
    else:
        for p in projects():
            if is_present(p):
                for key, val in (("user.name", ident["name"]), ("user.email", ident["email"])):
                    rc, out = run(["git", "-C", os.path.join(ROOT, p["path"]), "config", "--local", key])
                    if rc != 0 or out.strip() != val:
                        problem("git-identity:" + p["name"], "optional",
                                f"project {p['name']} has no local git {key} matching the identity", "set-identity")
                        break

    ps = projects()
    for p in ps:
        if p["state"] == "missing":
            problem("project-missing:" + p["name"], "required",
                    f"project {p['name']} is recorded but its folder is gone", "add-project")
        elif p["state"] == "unregistered":
            problem("project-unregistered:" + p["name"], "optional",
                    f"project {p['name']} exists but is not recorded", "register")
        if is_present(p):
            for need in p["requires"]:
                if need == "python":
                    continue
                if not shutil.which(need):
                    problem(f"project-dep:{p['name']}:{need}", "required",
                            f"project {p['name']} needs '{need}', which is not on PATH", "install-" + need)

    required_open = [x for x in problems if x["severity"] == "required"]
    result = {"ok": not required_open, "os": OS_NAME, "checked_at": now(), "tools": tools, "credentials": creds,
              "projects": ps, "problems": problems}

    # Memory: drop recorded projects whose folder is gone only as a flag (never silently), keep the rest.
    local["os"] = OS_NAME
    local["tools"] = {k: v.get("version", "") for k, v in tools.items()}
    d = local.setdefault("doctor", {})
    d["at"], d["ok"] = result["checked_at"], result["ok"]
    if cache is not None:
        d["clickup_auth"] = cache
    elif ca["state"] != "ok":
        d.pop("clickup_auth", None)
    try:
        save_local(local)
    except OSError:
        pass
    print(json.dumps(result, indent=2))
    return 0


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("list", "doctor", "register", "note", "notes", "identity"):
        print(__doc__)
        return 2
    cmd, args = sys.argv[1], sys.argv[2:]
    return {"list": cmd_list, "doctor": cmd_doctor, "register": cmd_register, "note": cmd_note,
            "notes": cmd_notes, "identity": cmd_identity}[cmd](args)


if __name__ == "__main__":
    sys.exit(main())
