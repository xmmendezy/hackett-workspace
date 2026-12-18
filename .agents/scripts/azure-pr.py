#!/usr/bin/env python3
"""azure-pr.py - Create (and approve, optionally complete) an Azure DevOps pull request via REST.

Cross-platform (Linux/macOS/Windows), standard library only. Port of azure-pr.sh with the same
CLI flags, stderr/stdout output and exit codes.

Token resolution (NEVER printed, logged, or committed):
  1) AZURE_DEVOPS_EXT_PAT env var
  2) ~/.config/azure/pat  (chmod 600 on POSIX)
The token only lives in memory and in the Authorization header of the HTTPS requests.

Writes are confirm-gated: pass --yes. Without it, nothing is written (exit 5) unless --dry-run.
This script NEVER merges unless --complete is passed explicitly.

Exit codes: 0 ok, 1 generic error, 2 usage, 3 PAT/auth/list problem, 4 config/repo missing,
5 write refused (no --yes), 6 PR creation failed.
"""
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(SCRIPT_DIR, "..", ".."))
CFG = os.path.join(ROOT, ".agents", "azure.json")

USAGE = """Usage: azure-pr.sh --repo <name> --source <branch> [options]
  --target <branch>     Target branch (default: dev)
  --title <text>        PR title (or --title-file <file>)
  --title-file <file>   Read PR title from the first line of <file>
  --body-file <file>    PR description (markdown)
  --draft               Create as a draft PR
  --approve             Attempt an Approve vote (OFF by default; Azure DevOps rejects self-approval)
  --no-approve          Do not approve (default)
  --complete            ALSO complete/merge (off by default; pass it when completion is intended)
  --auto-complete       Set auto-complete ONLY if the target has a reviewer policy
  --dry-run             Validate and print the plan; write nothing
  --yes                 Required to write
Token: AZURE_DEVOPS_EXT_PAT or ~/.config/azure/pat (chmod 600).
"""


def err(msg):
    """Print a line to stderr."""
    sys.stderr.write(msg + "\n")
    sys.stderr.flush()


def die(msg, code=1):
    """Print an error to stderr and exit with the given code."""
    err("ERROR: " + msg)
    sys.exit(code)


def lower(flag):
    """Render a boolean the way bash printed it (true/false)."""
    return "true" if flag else "false"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Do not follow redirects (curl without -L): a sign-in redirect must read as an auth failure."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def parse_args(argv):
    """Parse the CLI like the original case statement (first error wins, in order)."""
    opts = {
        "repo": "", "source": "", "target": "dev", "title": "", "title_file": "",
        "body_file": "", "draft": False, "approve": False, "complete": False,
        "auto_complete": False, "dry_run": False, "yes": False,
    }
    value_flags = {
        "--repo": "repo", "--source": "source", "--target": "target", "--title": "title",
        "--title-file": "title_file", "--body-file": "body_file",
    }
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg in value_flags:
            if i + 1 >= len(argv):
                sys.exit(1)  # bash: `shift 2` fails under set -e
            opts[value_flags[arg]] = argv[i + 1]
            i += 2
            continue
        if arg == "--draft":
            opts["draft"] = True
        elif arg == "--approve":
            opts["approve"] = True
        elif arg == "--no-approve":
            opts["approve"] = False
        elif arg == "--complete":
            opts["complete"] = True
        elif arg == "--auto-complete":
            opts["auto_complete"] = True
        elif arg == "--dry-run":
            opts["dry_run"] = True
        elif arg == "--yes":
            opts["yes"] = True
        elif arg in ("-h", "--help"):
            sys.stdout.write(USAGE)
            sys.exit(0)
        else:
            die("unknown argument: " + arg, 2)
        i += 1
    return opts


def read_token():
    """Resolve the PAT from the env var or the token file; strip CR/LF. Never printed."""
    pat = os.environ.get("AZURE_DEVOPS_EXT_PAT", "")
    pat_file = os.path.join(os.path.expanduser("~"), ".config", "azure", "pat")
    if not pat and os.path.isfile(pat_file):
        with open(pat_file, "r", encoding="utf-8", errors="replace") as fh:
            pat = fh.read()
    return pat.replace("\r", "").replace("\n", "")


def jget(text, path):
    """Return a dotted-path lookup from JSON text as a string ('' when missing/invalid)."""
    try:
        cur = json.loads(text)
    except Exception:
        return ""
    for part in path.split("."):
        if part == "":
            continue
        if isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (IndexError, ValueError):
                cur = None
        elif isinstance(cur, dict):
            cur = cur.get(part)
        else:
            cur = None
        if cur is None:
            break
    return "" if cur is None else str(cur)


class Client:
    """Minimal Azure DevOps REST client; returns (body, http_code) and never raises."""

    def __init__(self, org, base, pat):
        self.org = org
        self.base = base
        token = base64.b64encode((":" + pat).encode("utf-8")).decode("ascii")
        self.headers = {
            "Authorization": "Basic " + token,
            "Content-Type": "application/json",
        }

    def _request(self, method, url, data):
        body = data.encode("utf-8") if data else None
        req = urllib.request.Request(url, data=body, method=method, headers=self.headers)
        try:
            with OPENER.open(req) as resp:
                return resp.read().decode("utf-8", errors="replace"), str(resp.status)
        except urllib.error.HTTPError as exc:
            try:
                text = exc.read().decode("utf-8", errors="replace")
            except Exception:
                text = ""
            return text, str(exc.code)
        except Exception as exc:  # network/URL errors: curl reports HTTP code 000
            err("request failed: " + type(exc).__name__)
            return "", "000"

    def http(self, method, path, data=""):
        """Project-scoped request."""
        return self._request(method, self.base + path, data)

    def http_org(self, method, path, data=""):
        """Organization-scoped request."""
        return self._request(method, self.org + path, data)


def main(argv):
    opts = parse_args(argv)
    repo, source, target = opts["repo"], opts["source"], opts["target"]
    title = opts["title"]

    if not (repo and source):
        sys.stderr.write(USAGE)
        die("--repo and --source are required", 2)
    if not os.path.isfile(CFG):
        die("missing config: " + CFG, 4)

    if opts["title_file"]:
        if not os.path.isfile(opts["title_file"]):
            die("title file not found: " + opts["title_file"], 2)
        with open(opts["title_file"], "r", encoding="utf-8", errors="replace", newline="") as fh:
            line = fh.readline()
        title = line[:-1] if line.endswith("\n") else line  # head -n1 keeps a trailing CR
    if not title:
        title = source

    body = ""
    if opts["body_file"]:
        if not os.path.isfile(opts["body_file"]):
            die("body file not found: " + opts["body_file"], 2)
        with open(opts["body_file"], "r", encoding="utf-8", errors="replace", newline="") as fh:
            body = fh.read().rstrip("\n")  # $(cat file) strips trailing newlines

    try:
        with open(CFG, "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
        org = str(cfg["organization"])
        project = str(cfg["project"])
    except Exception as exc:
        err("ERROR: invalid config " + CFG + ": " + type(exc).__name__)
        return 1
    enc_project = urllib.parse.quote(project, safe="")
    base = org + "/" + enc_project

    # --- token (never echoed) ---
    pat = read_token()
    if not pat:
        die(
            "PAT required (local only). Run in YOUR terminal (never in chat):\n"
            "  mkdir -p ~/.config/azure && chmod 700 ~/.config/azure\n"
            "  read -rs AZURE_DEVOPS_EXT_PAT\n"
            "  printf '%s' \"$AZURE_DEVOPS_EXT_PAT\" > ~/.config/azure/pat && chmod 600 ~/.config/azure/pat\n"
            "  unset AZURE_DEVOPS_EXT_PAT\n"
            "Then re-run.",
            3,
        )
    client = Client(org, base, pat)
    del pat

    # --- validate + identity ---
    rbody, code = client.http_org("GET", "/_apis/connectionData?api-version=7.1-preview.1")
    if code != "200":
        die("PAT auth failed (HTTP %s). Update ~/.config/azure/pat." % code, 3)
    me_id = jget(rbody, "authenticatedUser.id")
    me_name = jget(rbody, "authenticatedUser.providerDisplayName")
    if not me_id:
        die("could not resolve the PAT identity (HTTP %s)" % code, 3)

    # --- repo id ---
    rbody, code = client.http("GET", "/_apis/git/repositories?api-version=7.1")
    if code != "200":
        die("cannot list repositories (HTTP %s)" % code, 3)
    repo_id = ""
    try:
        for item in json.loads(rbody).get("value", []):
            if item.get("name") == repo:
                repo_id = item["id"]
                break
    except Exception:
        return 1
    if not repo_id:
        die("repository not found: " + repo, 4)

    src_ref = "refs/heads/" + source
    tgt_ref = "refs/heads/" + target
    err("repo=%s id=%s | %s -> %s | as=%s (%s)" % (repo, repo_id, src_ref, tgt_ref, me_name, me_id))

    # --- existing active PR (idempotency) ---
    rbody, code = client.http(
        "GET",
        "/_apis/git/repositories/%s/pullrequests?searchCriteria.sourceRefName=%s"
        "&searchCriteria.targetRefName=%s&searchCriteria.status=active&api-version=7.1"
        % (repo_id, src_ref, tgt_ref),
    )
    pr_id = ""
    if code == "200":
        pr_id = jget(rbody, "value.0.pullRequestId")
    if pr_id:
        err("reusing existing active PR #" + pr_id)
        created = False
    else:
        created = True

    err("PLAN: %s PR '%s' draft=%s approve=%s complete=%s autoComplete=%s" % (
        "create" if created else "reuse", title, lower(opts["draft"]), lower(opts["approve"]),
        lower(opts["complete"]), lower(opts["auto_complete"])))
    if opts["dry_run"]:
        return 0
    if not opts["yes"]:
        die("write refused: pass --yes (or use --dry-run)", 5)

    # --- create ---
    if created:
        data = json.dumps({
            "sourceRefName": src_ref,
            "targetRefName": tgt_ref,
            "title": title,
            "description": body,
            "isDraft": opts["draft"],
        })
        rbody, code = client.http("POST", "/_apis/git/repositories/%s/pullrequests?api-version=7.1" % repo_id, data)
        if code not in ("200", "201"):
            err(rbody)
            die("PR creation failed (HTTP %s)" % code, 6)
        pr_id = jget(rbody, "pullRequestId")

    pr_url = "%s/%s/_git/%s/pullrequest/%s" % (org, enc_project, repo, pr_id)

    # --- approve (default off) ---
    approved = False
    if opts["approve"] and pr_id:
        _, code = client.http(
            "POST",
            "/_apis/git/repositories/%s/pullrequests/%s/reviewers/%s?api-version=7.1" % (repo_id, pr_id, me_id),
            '{"vote":10,"id":"%s"}' % me_id,
        )
        if code == "200":
            approved = True
        else:
            err("WARN: approve failed (HTTP %s) — Azure DevOps rejects self-approval; "
                "continuing (dev has no reviewer policy)." % code)

    # --- optional auto-complete (only if target has a reviewer policy) ---
    auto_done = False
    if opts["auto_complete"] and pr_id:
        rbody, code = client.http("GET", "/_apis/policy/configurations?api-version=7.1")
        has_policy = False
        if code == "200":
            try:
                for pol in json.loads(rbody).get("value", []):
                    if not (pol.get("isEnabled") and pol.get("isBlocking")):
                        continue
                    if (pol.get("type") or {}).get("displayName") != "Minimum number of reviewers":
                        continue
                    for scope in (pol.get("settings", {}).get("scope") or []):
                        if scope.get("repositoryId") == repo_id and scope.get("refName") == tgt_ref:
                            has_policy = True
            except Exception:
                return 1
        if has_policy:
            data = json.dumps({
                "autoCompleteSetBy": {"id": me_id},
                "completionOptions": {"deleteSourceBranch": False, "mergeStrategy": "noFastForward",
                                      "transitionWorkItems": False},
            })
            _, code = client.http("PATCH", "/_apis/git/repositories/%s/pullrequests/%s?api-version=7.1"
                                  % (repo_id, pr_id), data)
            if code == "200":
                auto_done = True
            else:
                err("WARN: auto-complete failed (HTTP %s)" % code)
        else:
            err("auto-complete skipped: no reviewer policy on " + tgt_ref)

    # --- optional complete (destructive; explicit only) ---
    # Azure answers 200 to the PATCH even when it ignores it (e.g. the merge of a just-created PR is still being
    # computed), so wait for the merge, ask for completion, then confirm the PR really reached "completed".
    completed = False
    if opts["complete"] and pr_id:
        pr_path = "/_apis/git/repositories/%s/pullrequests/%s?api-version=7.1" % (repo_id, pr_id)
        deadline = time.time() + 60
        rbody, code = client.http("GET", pr_path)
        while jget(rbody, "mergeStatus") in ("queued", "notSet") and time.time() < deadline:
            time.sleep(3)
            rbody, code = client.http("GET", pr_path)
        commit = jget(rbody, "lastMergeSourceCommit.commitId")
        if jget(rbody, "mergeStatus") not in ("succeeded", ""):
            err("WARN: merge status is '%s' (%s); PR left open" % (
                jget(rbody, "mergeStatus"), jget(rbody, "mergeFailureMessage") or "no detail"))
        elif commit:
            data = json.dumps({
                "status": "completed",
                "lastMergeSourceCommit": {"commitId": commit},
                "completionOptions": {"deleteSourceBranch": False, "mergeStrategy": "noFastForward",
                                      "transitionWorkItems": False},
            })
            pbody, code = client.http("PATCH", pr_path, data)
            if code != "200":
                err("WARN: complete failed (HTTP %s); PR left open" % code)
            else:
                while time.time() < deadline:
                    rbody, _ = client.http("GET", pr_path)
                    if jget(rbody, "status") == "completed":
                        completed = True
                        break
                    time.sleep(3)
                if not completed:
                    err("WARN: complete was accepted (HTTP 200) but the PR is '%s' (mergeStatus %s, %s); PR left open" % (
                        jget(rbody, "status"), jget(rbody, "mergeStatus"),
                        jget(rbody, "mergeFailureMessage") or "no failure message"))
        else:
            err("WARN: could not read lastMergeSourceCommit; complete skipped")

    try:
        pr_number = int(pr_id)
    except ValueError:
        err("ERROR: could not determine the pull request id")
        return 1
    sys.stdout.write(json.dumps({
        "repo": repo, "prId": pr_number, "url": pr_url,
        "approved": approved, "completed": completed, "autoComplete": auto_done,
    }) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
