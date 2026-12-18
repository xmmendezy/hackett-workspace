#!/usr/bin/env python3
"""workspace-setup-deps.py - install a worktree's dependencies from ITS OWN lockfiles.

Cross-platform (Linux, macOS, Windows), standard library only (Python >= 3.9).

WHY THIS EXISTS
  A fresh worktree has NO node_modules and NO .venv (both git-ignored and not shared with the main repo). A
  missing/stale install produces misleading failures ("Cannot find module X", "ModuleNotFoundError", "TS2307") that
  look like broken code. A symlink or a hardlink copy of the main repo's tree does NOT fix it: it can be OLDER than
  the branch's lockfile. This script installs from the lockfiles, exactly like CI, so verification is trustworthy.

USAGE (from the workspace root)
  python3 .agents/scripts/workspace-setup-deps.py [--refresh-pnpm-lock] [--dry-run] <CODE> [repo ...]
  python3 .agents/scripts/workspace-setup-deps.py [--refresh-pnpm-lock] [--dry-run] --dir <WORKTREE_ROOT> [repo ...]
  python3 .agents/scripts/workspace-setup-deps.py [--dry-run] --workspace [project ...]   # main checkouts of the added projects

  python3 .agents/scripts/workspace-setup-deps.py AIBL-1011                 # every worktree under code/
  python3 .agents/scripts/workspace-setup-deps.py AIBL-1011 web-ui app-api
  python3 .agents/scripts/workspace-setup-deps.py --dir .agents/releases/2026-11-20 web-ui
  python3 .agents/scripts/workspace-setup-deps.py --refresh-pnpm-lock AIBL-1011 web-ui
  python3 .agents/scripts/workspace-setup-deps.py --dry-run AIBL-1011       # print the plan, run nothing

<WORKTREE_ROOT> is any directory holding code/<repo>/ worktrees: a ticket folder or a release folder.
Without repo names, every directory under <WORKTREE_ROOT>/code/ is a project. Repo names must exist there.

--refresh-pnpm-lock: when pnpm-lock.yaml is out of date with package.json (ERR_PNPM_OUTDATED_LOCKFILE), first run
  `pnpm install --lockfile-only`, then the normal frozen install. The refreshed pnpm-lock.yaml is marked
  skip-worktree (stale upstream) so it never shows in status or `add -A`.
--dry-run: print the recipe and the exact commands per repo; install nothing, change nothing (no git writes, no rm).

RECIPE (chosen by what the worktree contains, never by the repo name)
  package.json + (pnpm-lock.yaml or "packageManager": "pnpm...")  -> pnpm install --frozen-lockfile (via corepack if present)
  package.json + package-lock.json                                -> npm ci --no-audit --no-fund
  requirements.txt or pyproject.toml                               -> uv venv .venv --python 3.12 + uv pip install + uv pip check
  (a worktree may match both a node and a python recipe; both run)

HEAVY COMMANDS
  Installs run one at a time through safe-run.py (global lock + thermal guards, --wait for the lock, --timeout 1800).
  Do NOT wrap this script in safe-run yourself: the lock is not re-entrant.

ENV: DEP_WAIT = seconds to wait for the global lock (default 900).
Exit: 0 ok, 1 install failed (or killed), 64 usage / unknown repo, 66 worktree root not found.
"""
import json
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
SAFE_RUN = os.path.join(ROOT, ".agents", "scripts", "safe-run.py")
IS_WIN = os.name == "nt"
KILLED_EXITS = (137, 134, 139)
USAGE = ("usage: python3 .agents/scripts/workspace-setup-deps.py [--refresh-pnpm-lock] [--dry-run] <CODE> [repo ...]\n"
         "       python3 .agents/scripts/workspace-setup-deps.py [--refresh-pnpm-lock] [--dry-run] --dir <WORKTREE_ROOT> "
         "[repo ...]")


class Stop(Exception):
    """Abort the whole run with an exit code."""

    def __init__(self, code):
        Exception.__init__(self, code)
        self.code = code


def out(msg=""):
    sys.stdout.write(msg + "\n")
    sys.stdout.flush()


def err(msg):
    sys.stderr.write(msg + "\n")
    sys.stderr.flush()


def lock_wait():
    try:
        return str(int(os.environ.get("DEP_WAIT", "900")))
    except ValueError:
        return "900"


def quote(args):
    return " ".join(a if re.match(r"^[\w@%+=:,./\\-]+$", a) else json.dumps(a) for a in args)


# ---------------------------------------------------------------- detection

def venv_python(wt):
    sub = ("Scripts", "python.exe") if IS_WIN else ("bin", "python")
    return os.path.join(wt, ".venv", *sub)


def read_text(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def node_manager(wt):
    """'pnpm' when the repo declares it, 'npm' when it has package-lock.json, '' otherwise (no usable node project)."""
    pkg = os.path.join(wt, "package.json")
    if not os.path.isfile(pkg):
        return ""
    if os.path.isfile(os.path.join(wt, "pnpm-lock.yaml")) or re.search(
            r'"packageManager"\s*:\s*"pnpm', read_text(pkg)):
        return "pnpm"
    if os.path.isfile(os.path.join(wt, "package-lock.json")):
        return "npm"
    return ""


def python_project(wt):
    """The manifest a python recipe installs from: requirements.txt, else pyproject.toml, else ''."""
    for name in ("requirements.txt", "pyproject.toml"):
        if os.path.isfile(os.path.join(wt, name)):
            return name
    return ""


def newer(a, b):
    """True when file a exists and is strictly newer than b."""
    try:
        return os.path.getmtime(a) > os.path.getmtime(b)
    except OSError:
        return False


def node_is_current(wt, manager):
    """True when the installed tree is at least as new as the manifests it was built from."""
    if manager == "pnpm":
        marker = os.path.join(wt, "node_modules", ".modules.yaml")
        lock = os.path.join(wt, "pnpm-lock.yaml")
    else:
        marker = os.path.join(wt, "node_modules", ".package-lock.json")
        lock = os.path.join(wt, "package-lock.json")
    if not os.path.isfile(marker):
        return False
    if manager == "pnpm":  # installs made before the esbuild public hoist (see install step) are not current
        try:
            with open(marker, encoding="utf-8") as fh:
                if not re.search(r"^publicHoistPattern:[ \t]*\n(?:[ \t]+- .*\n)*[ \t]+- ['\"]?esbuild['\"]?[ \t]*\n", fh.read(), re.M):
                    return False
        except OSError:
            return False
    return not newer(os.path.join(wt, "package.json"), marker) and not newer(lock, marker)


# ---------------------------------------------------------------- running

def git(wt, args):
    """Run a git command in wt, quietly; return the exit code (127 when git is missing)."""
    try:
        return subprocess.run(["git", "-C", wt] + args, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL).returncode
    except OSError:
        return 127


def hint(repo, manager):
    err("[%s] INSTALL FAILED (%s)." % (repo, manager))
    if manager == "pnpm":
        err("[%s] If pnpm reported ERR_PNPM_OUTDATED_LOCKFILE, the repo's pnpm-lock.yaml is out of date with "
            "package.json - a REPO issue, not this worktree. Refresh it with: python3 "
            ".agents/scripts/workspace-setup-deps.py --refresh-pnpm-lock <CODE> %s (commit the refreshed lockfile only "
            "if the user decided so)." % (repo, repo))
    err("[%s] Fix the install before any build/test; never judge the repo's code from this failure." % repo)


class Runner:
    def __init__(self, dry):
        self.dry = dry

    def heavy(self, wt, cmd):
        """Run `cmd` in wt through safe-run.py. True on VERDICT=OK EXIT=0. Raises Stop when the child was killed."""
        argv = [sys.executable, SAFE_RUN, "--cwd", wt, "--timeout", "1800", "--wait", lock_wait(), "--"] + cmd
        if self.dry:
            out("    [dry-run] (cwd %s) safe-run: %s" % (wt, quote(cmd)))
            return True
        res = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        text = res.stdout.decode("utf-8", errors="replace")
        sys.stdout.write(text if text.endswith("\n") or not text else text + "\n")
        sys.stdout.flush()
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        last = lines[-1] if lines else ""
        m = re.match(r"^VERDICT=OK EXIT=(\d+)\b", last)
        if not m:
            err("safe-run did not report VERDICT=OK (last line: %s)" % (last or "<empty>"))
            return False
        code = int(m.group(1))
        if code in KILLED_EXITS:
            err("The command was KILLED (EXIT=%d, likely out of memory). Stopping; do not start another heavy step "
                "before freeing resources." % code)
            raise Stop(1)
        return code == 0

    def plain(self, wt, cmd):
        """Run a cheap command (venv creation) outside the heavy wrapper."""
        if self.dry:
            out("    [dry-run] (cwd %s) %s" % (wt, quote(cmd)))
            return True
        try:
            return subprocess.run(cmd, cwd=wt).returncode == 0
        except OSError as exc:
            err("ERROR: cannot run %s: %s" % (cmd[0], exc))
            return False


def remove_symlink(path, dry):
    """Remove a symlink (or Windows junction) without touching its target."""
    if dry:
        return
    try:
        os.unlink(path)
    except (PermissionError, IsADirectoryError, OSError):
        os.rmdir(path)  # Windows directory junction


def is_link(path):
    if os.path.islink(path):
        return True
    junction = getattr(os.path, "isjunction", None)
    return bool(junction and junction(path))


# ---------------------------------------------------------------- recipes

def sync_node(runner, repo, wt, manager, refresh):
    dry = runner.dry
    pnpm = None
    if manager == "pnpm":
        corepack = shutil.which("corepack")
        pnpm_bin = shutil.which("pnpm")
        pnpm = [corepack, "pnpm"] if corepack else ([pnpm_bin] if pnpm_bin else None)
        if pnpm is None and not dry:
            err("ERROR: neither corepack nor pnpm found in PATH")
            hint(repo, "pnpm")
            return False
        pnpm = pnpm or ["pnpm"]
        if refresh:
            out("[%s] refreshing pnpm-lock.yaml from package.json (pnpm install --lockfile-only) ..." % repo)
            if not runner.heavy(wt, pnpm + ["install", "--lockfile-only"]):
                hint(repo, "pnpm")
                return False
        # The lock on dev is stale vs package.json: the rewrite is an install artifact, never ticket work. Hide it from
        # status / `add -A` (skip-worktree is per worktree; content and mtime stay). Idempotent.
        if (git(wt, ["ls-files", "--error-unmatch", "pnpm-lock.yaml"]) == 0
                and git(wt, ["diff", "--quiet", "--", "pnpm-lock.yaml"]) == 1):
            if dry:
                out("    [dry-run] git -C %s update-index --skip-worktree pnpm-lock.yaml" % wt)
            else:
                git(wt, ["update-index", "--skip-worktree", "pnpm-lock.yaml"])
            out("[%s] pnpm-lock.yaml differs from the branch (stale upstream): marked skip-worktree so it is never "
                "committed" % repo)

    if node_is_current(wt, manager):
        out("[%s] OK - node_modules matches the lockfile (%s)" % (repo, manager))
        return True

    nm = os.path.join(wt, "node_modules")
    if is_link(nm):  # a symlinked tree can never be trusted
        out("[%s] replacing a symlinked node_modules with a real one ..." % repo)
        if dry:
            out("    [dry-run] remove symlink %s" % nm)
        else:
            remove_symlink(nm, dry)

    if manager == "pnpm":
        out("[%s] installing from pnpm-lock.yaml (pnpm install --frozen-lockfile) ..." % repo)
        # The repo's own lockfile (package-lock.json / npm ci) puts `esbuild` at the top level; pnpm does not,
        # so tests importing it (chat/pilot/screen.test.ts) fail only here. Mirror the npm layout for it.
        ok = runner.heavy(wt, pnpm + ["install", "--frozen-lockfile", "--public-hoist-pattern=esbuild",
                                       "--config.confirmModulesPurge=false"])
    else:
        npm = shutil.which("npm")
        if npm is None and not dry:
            err("ERROR: npm not found in PATH")
            hint(repo, "npm")
            return False
        out("[%s] installing from package-lock.json (npm ci) ..." % repo)
        ok = runner.heavy(wt, [npm or "npm", "ci", "--no-audit", "--no-fund"])
    if not ok:
        hint(repo, manager)
        return False
    out("[%s] done" % repo)
    return True


def sync_python(runner, repo, wt, manifest):
    dry = runner.dry
    uv = shutil.which("uv")
    if uv is None and not dry:
        err("ERROR: uv not found in PATH")
        return False
    uv = uv or "uv"
    venv = os.path.join(wt, ".venv")
    if is_link(venv):
        out("[%s] replacing a symlinked .venv with a real one ..." % repo)
        if dry:
            out("    [dry-run] remove symlink %s" % venv)
        else:
            remove_symlink(venv, dry)

    py = venv_python(wt)
    if not os.access(py, os.X_OK) or not os.path.isfile(py):
        out("[%s] creating .venv ..." % repo)
        if not runner.plain(wt, [uv, "venv", ".venv", "--python", "3.12"]):
            return False

    rel_py = os.path.relpath(py, wt)
    if manifest == "requirements.txt":
        args = ["-r", "requirements.txt"]
        if os.path.isfile(os.path.join(wt, "requirements-dev.txt")):
            args += ["-r", "requirements-dev.txt"]
    else:
        args = ["-r", "pyproject.toml"]
    out("[%s] syncing venv from %s ..." % (repo, manifest))
    if not runner.heavy(wt, [uv, "pip", "install", "--python", rel_py] + args):
        return False
    if not runner.heavy(wt, [uv, "pip", "check", "--python", rel_py]):
        return False
    out("[%s] done" % repo)
    return True


def sync_repo(runner, repo, wt, refresh):
    manager = node_manager(wt)
    pyman = python_project(wt)
    if os.path.isfile(os.path.join(wt, "package.json")) and not manager:
        out("[%s] SKIP node - package.json without pnpm-lock.yaml / package-lock.json (nothing to install from)" % repo)
    if not manager and not pyman:
        out("[%s] SKIP - no recognised project (package.json + lockfile, requirements.txt or pyproject.toml)" % repo)
        return True
    if runner.dry:
        names = []
        if manager == "pnpm":
            names.append("pnpm install --frozen-lockfile")
        elif manager == "npm":
            names.append("npm ci --no-audit --no-fund")
        if pyman:
            names.append("uv venv + uv pip install (%s) + uv pip check" % pyman)
        out("[%s] recipe: %s" % (repo, "; ".join(names)))
    ok = True
    if manager:
        ok = sync_node(runner, repo, wt, manager, refresh)
    if ok and pyman:
        ok = sync_python(runner, repo, wt, pyman)
    return ok


# ---------------------------------------------------------------- main

def main(argv):
    args = list(argv)
    refresh = False
    dry = False
    while args and args[0] in ("--refresh-pnpm-lock", "--dry-run"):
        if args.pop(0) == "--dry-run":
            dry = True
        else:
            refresh = True
    if not args:
        err(USAGE if not (refresh or dry) else "ERROR: <CODE> or --dir <WORKTREE_ROOT> is required\n" + USAGE)
        return 64

    workspace_mode = args[0] == "--workspace"
    if workspace_mode:  # the MAIN checkouts of the workspace's projects (used right after a project is added)
        args.pop(0)
        root, label = ROOT, "workspace projects"
    elif args[0] == "--dir":
        args.pop(0)
        if not args:
            err("ERROR: --dir requires a worktree root")
            return 64
        root = args.pop(0)
        if not os.path.isabs(root):
            root = os.path.join(ROOT, root)
        label = os.path.basename(os.path.normpath(root))
    else:
        code = args.pop(0)
        root = os.path.join(ROOT, ".agents", "tickets", code)
        label = "ticket " + code
    root = os.path.normpath(root)

    if not os.path.isdir(root):
        err("ERROR: worktree root not found: " + root)
        return 66

    code_dir = root if workspace_mode else os.path.join(root, "code")
    if workspace_mode:
        try:
            with open(os.path.join(ROOT, "workspace.json"), encoding="utf-8") as f:
                names = [r.get("path") or r.get("name") for r in json.load(f).get("repos", [])]
        except (OSError, ValueError):
            names = []
        available = sorted(n for n in names if n and os.path.exists(os.path.join(ROOT, n, ".git")))
    else:
        available = sorted(d for d in (os.listdir(code_dir) if os.path.isdir(code_dir) else [])
                           if os.path.isdir(os.path.join(code_dir, d)) and not d.startswith("."))
    repos = args if args else available
    for repo in repos:
        if repo not in available:
            err("ERROR: unknown repo '%s' - no worktree at %s (available: %s)"
                % (repo, os.path.join(code_dir, repo), ", ".join(available) or "none"))
            return 64

    out("== worktree dependencies - %s%s ==" % (label, " (dry-run)" if dry else ""))
    runner = Runner(dry)
    try:
        for repo in repos:
            if not sync_repo(runner, repo, os.path.join(code_dir, repo), refresh):
                return 1
    except Stop as stop:
        return stop.code
    out("== all requested worktrees have lockfile-accurate dependencies ==")
    out("Next: run the repo's verification (check / check-full).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
