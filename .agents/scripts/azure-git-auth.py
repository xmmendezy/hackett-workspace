#!/usr/bin/env python3
"""azure-git-auth.py - make git use the Azure DevOps PAT stored in ~/.config/azure/pat.

Cross-platform (Linux/macOS/Windows), standard library only. Port of azure-git-auth.sh.

WHY THIS EXISTS
  The code repos' remotes used to embed a credential in the URL. When that embedded token
  expired, `git push` failed with "Authentication failed" even though the PAT file was valid
  and present - git never consulted it because no credential helper was configured.

  This script installs a host-scoped credential helper that reads the PAT file (the token is
  never printed, logged, or written to git config), strips any embedded credential from the
  three remotes, and verifies the authentication with a read-only `ls-remote`.

USAGE (from anywhere)
  python3 .agents/scripts/azure-git-auth.py [repo ...]   # default: web-ui app-api aix-ai-api
  python3 .agents/scripts/azure-git-auth.py --helper-only   # only install the credential helper (before a first clone)

IDEMPOTENT. Exit: 0 ok, 2 usage, 3 no PAT file, 4 auth test failed.
"""
import json
import os
import re
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
PAT_FILE = os.path.join(os.path.expanduser("~"), ".config", "azure", "pat")


def workspace_repos():
    """{name: (path, clean remote)} from workspace.json; the userinfo is stripped from every remote."""
    try:
        with open(os.path.join(ROOT, "workspace.json"), encoding="utf-8") as f:
            repos = json.load(f).get("repos", [])
    except (OSError, ValueError):
        return {}
    return {r["name"]: (r.get("path") or r["name"], re.sub(r"^(https?://)[^/@]+@", r"\1", r.get("remote") or ""))
            for r in repos if r.get("name")}


# Host-scoped helper: reads the PAT file at credential time (git runs it through its own sh,
# also on Windows). The token is never in the config.
HELPER = '!f() { echo username=x; echo "password=$(cat $HOME/.config/azure/pat)"; }; f'


def err(msg):
    """Print a line to stderr."""
    sys.stderr.write(msg + "\n")
    sys.stderr.flush()


def run_git(args, quiet=False):
    """Run git; return the exit code (127 when git is missing)."""
    try:
        if quiet:
            return subprocess.run(["git"] + args, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL).returncode
        return subprocess.run(["git"] + args).returncode
    except FileNotFoundError:
        err("ERROR: git not found in PATH")
        return 127


def main(argv):
    helper_only = argv == ["--helper-only"]
    known = workspace_repos()
    repos = [] if helper_only else (list(argv) if argv else [
        n for n, (pth, _) in known.items() if os.path.exists(os.path.join(ROOT, pth, ".git"))])
    unknown = [r for r in repos if r not in known]
    if unknown:
        err("ERROR: not in workspace.json: " + ", ".join(unknown))
        return 2

    if not os.path.isfile(PAT_FILE):
        err("ERROR: PAT file not found: " + PAT_FILE)
        err("Store the Azure DevOps PAT locally (chmod 600) and re-run. Never paste it in chat.")
        return 3

    rc = run_git(["config", "--global", "credential.https://dev.azure.com.helper", HELPER])
    if rc != 0:
        return 1

    if helper_only:
        print("git credential helper installed (reads %s; the token is never printed)" % PAT_FILE)
        return 0

    for repo in repos:
        path = os.path.join(ROOT, known[repo][0])
        git_marker = os.path.join(path, ".git")
        if not os.path.isdir(git_marker) and not os.path.isfile(git_marker):
            err("ERROR: repo not found: " + path)
            return 2
        # Clean remote: no embedded credential, so git always consults the helper above.
        if run_git(["-C", path, "remote", "set-url", "origin", known[repo][1]]) != 0:
            return 1

    failed = False
    for repo in repos:
        path = os.path.join(ROOT, known[repo][0])
        if run_git(["-C", path, "ls-remote", "--heads", "origin", "dev"], quiet=True) == 0:
            print("AUTH OK " + repo)
        else:
            err("AUTH FAILED " + repo)
            failed = True

    if failed:
        err("ERROR: authentication failed — the PAT may be expired. Refresh " + PAT_FILE + " locally.")
        return 4

    print("git auth ready (helper reads %s; the token is never printed)" % PAT_FILE)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
