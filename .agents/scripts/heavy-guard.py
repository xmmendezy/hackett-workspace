#!/usr/bin/env python3
"""heavy-guard.py — Claude Code PreToolUse hook (matcher: Bash).

Heavy commands (builds, tests, repo-wide typecheck/lint, docker build) have overheated and shut
down this machine, so they MUST run through `.agents/scripts/safe-run.sh` (global flock + thermal /
memory / timeout guards), one at a time. The authoritative list is in
`.agents/rules/execution-limits.md`; the patterns below implement it.

Behaviour (stdin = hook JSON, stdout = hook JSON decision):
  * not heavy                                   -> no output (normal permission flow)
  * heavy, alone (optionally `cd X &&`, simple
    filters like `| tail`)                      -> REWRITTEN to `safe-run.sh -- sh -c '<cmd>'`
                                                   (+ Bash timeout raised to 600s)
  * heavy mixed with other commands, put in the
    background (&), or next to a safe-run call  -> DENIED with instructions (never silently
                                                   widen permissions for a compound command)
  * dependency installs (npm ci/install, pnpm, uv)-> DENIED: use workspace-setup-deps.py (global tool installs `-g` are allowed)
  * a SUB-AGENT (hook input carries `agent_id`) running a heavy command or a safe-run call
                                                -> DENIED (rule: sub-agents never run heavy
                                                   commands; they report them to the orchestrator)
  * internal error                              -> fail closed if the raw text looks heavy

Output compaction (rtk): for every command that passes (and INSIDE the safe-run wrapper for heavy
ones) the command is rewritten with `rtk rewrite` (e.g. `git status` -> `rtk git status`,
`git log` -> `rtk git log`), which cuts the tokens of command output. `tsc` is NEVER rewritten and `rtk tsc` is
DENIED: `rtk tsc` runs a global/newer TypeScript, not the project's (false TS5108 errors, nothing really checked).
The typecheck always uses the project's own TypeScript: `node node_modules/typescript/bin/tsc --noEmit`. This part never grants
permissions (no permissionDecision). Rewrites that would FILTER content the agent may need in full
are vetoed (RTK_VETO: read/grep/find/tree/curl/wget/jq/wc/diff/json, `git diff`, `git show`).
Disable with env AIX_RTK=0. Commands with newlines (scripts/heredocs) are never rewritten.

NOTE: safe-run.sh always exits 0; the real result is its last line `VERDICT=OK EXIT=<n>` (or
TEMP_ABORT / MEM_ABORT / TIMEOUT / LOCK_BUSY). The agent must read that line.
"""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SAFE_RUN_PY = str(ROOT / ".agents" / "scripts" / "safe-run.py")
WRAPPER = ("python3 " if os.name != "nt" else shlex.quote(sys.executable) + " ") + shlex.quote(SAFE_RUN_PY)
SAFE_RUN_TIMEOUT = 570  # seconds; keeps the verdict line inside the Bash tool max (600000 ms)
BASH_TOOL_TIMEOUT_MS = 600000

SEPARATORS = {";", "&&", "||", "|", "|&", "&", "(", ")", ";;"}
WRAPPERS = {"rtk", "npx", "time", "nice", "env", "command", "exec", "corepack", "nohup", "timeout", "xargs"}
SHELLS = {"sh", "bash", "zsh", "dash"}
LIGHT_FLAGS = {"--help", "-h", "--version", "-V"}
RTK_META = {"test", "err", "summary", "proxy"}
# Commands allowed next to a heavy one in a "pure" heavy invocation (rewritable).
AUX_OK = {"cd", "echo", "true", "tail", "head", "grep", "wc", "tee", "export", "pwd", ":"}

# `rtk <sub>` rewrites that filter/trim content: keep the raw command instead.
RTK_VETO = {"read", "grep", "find", "tree", "curl", "wget", "jq", "wc", "diff", "json"}
RTK_VETO_GIT = {"diff", "show"}
RTK_VITEST_SUBCMDS = {"related", "watch", "dev", "bench", "typecheck", "list", "init", "dev"}

HEAVY = [
    r"^npm (run )?(build|test)\b",
    r"^(pnpm|yarn|bun)( run)? (build|test)\b",
    r"^(nest|next) build\b",
    r"^tsc\b",
    r"^eslint\b",
    r"^npm run lint\b",
    r"^next lint\b",
    r"^(vitest|jest)\b",
    r"^pytest\b",
    r"^python -m (pytest|ruff)\b",
    r"^ruff check\b",
    r"^uv run (python -m )?(pytest|ruff)\b",
    r"^docker (buildx )?build\b",
    r"^docker compose build\b",
]
INSTALL = [
    r"^(npm|pnpm|yarn|bun) (ci|install|i|add)\b",
    r"^uv (pip install|sync)\b",
    r"^pip3? install\b",
]
HEAVY_RE = [re.compile(p) for p in HEAVY]
GLOBAL_FLAGS = {"-g", "--global"}
INSTALL_RE = [re.compile(p) for p in INSTALL]
LOOKS_HEAVY = re.compile(
    r"(npm (run )?(build|test|ci|install)|(nest|next) build|\btsc\b|\beslint\b|vitest|jest|"
    r"pytest|ruff check|docker (buildx )?build|pnpm (install|build|test))"
)


HEREDOC_RE = re.compile(r"(?<!<)<<(?!<)-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")


def preprocess(cmd):
    """Drop heredoc bodies (data, not commands) and turn newlines into `;` (a newline separates
    commands in shell, but shlex would treat it as plain whitespace)."""
    kept, pending = [], []
    for line in cmd.split("\n"):
        if pending:
            if line.strip() == pending[0]:
                pending.pop(0)
            continue
        kept.append(line)
        pending.extend(m.group(2) for m in HEREDOC_RE.finditer(line))
    return " ; ".join(kept)


def tokenize(cmd):
    lex = shlex.shlex(preprocess(cmd), posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    return list(lex)


def split_segments(tokens):
    segs, cur = [], []
    for t in tokens:
        if t in SEPARATORS:
            if cur:
                segs.append((cur, t))
            else:
                segs.append(([], t))
            cur = []
        else:
            cur.append(t)
    if cur:
        segs.append((cur, ""))
    return segs


def canon(seg):
    """Reduce a segment to a canonical `first-word rest...` string for matching."""
    t = list(seg)
    while t:
        w = t[0]
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", w):
            t.pop(0)
            continue
        base = os.path.basename(w)
        if re.match(r"^python[0-9.]*$", base):
            base = "python"
        if base in WRAPPERS:
            was_rtk = base == "rtk"
            t.pop(0)
            if base in {"npx", "env", "nohup", "timeout", "xargs"}:
                while t and t[0].startswith("-"):
                    t.pop(0)
            if base == "timeout" and t and re.match(r"^[0-9.]+[smhd]?$", t[0]):
                t.pop(0)
            if was_rtk and t and t[0] in RTK_META:
                t.pop(0)
            elif was_rtk and t and t[0] == "lint":
                t[0] = "eslint"  # `rtk lint` runs eslint
            continue
        t[0] = base
        break
    return " ".join(t)


def classify(cmd):
    """Return (heavy, installs, safe_runs, others, background) lists/flags from a command."""
    segs = split_segments(tokenize(cmd))
    heavy, installs, safe_runs, others, background = [], [], [], [], False
    for tokens, sep in segs:
        if not tokens:
            continue
        c = canon(tokens)
        first = c.split(" ", 1)[0] if c else ""
        if first in SHELLS and "-c" in tokens and tokens.index("-c") + 1 < len(tokens):
            h2, i2, s2, o2, b2 = classify(tokens[tokens.index("-c") + 1])  # sh -c '<inner>'
            heavy += h2
            installs += i2
            safe_runs += s2
            others += o2
            background = background or b2
            if not (h2 or i2 or s2):
                others.append(first)
            continue
        if first in ("safe-run.sh", "safe-run.py") or (
            first in ("python3", "python", "py") and any(t.endswith("safe-run.py") for t in tokens[1:3])
        ):
            safe_runs.append(c)
        elif LIGHT_FLAGS & set(tokens):  # `--help` / `--version` never run anything heavy
            others.append(first)
        elif any(r.search(c) for r in INSTALL_RE) and not (
            first in ("npm", "pnpm", "yarn", "bun") and GLOBAL_FLAGS & set(tokens)
        ):  # a GLOBAL tool install (`npm install -g clickup-cli`) is not a project dependency install
            installs.append(c)
        elif any(r.search(c) for r in HEAVY_RE):
            heavy.append(c)
            if sep == "&":
                background = True
        else:
            others.append(first)
    return heavy, installs, safe_runs, others, background


def uses_rtk_tsc(cmd):
    """True when a segment runs `rtk tsc` (at any position, e.g. after `safe-run.py ... --`)."""
    for tokens, _ in split_segments(tokenize(cmd)):
        for a, b in zip(tokens, tokens[1:]):
            if os.path.basename(a) == "rtk" and b == "tsc":
                return True
    return False


def rtk_vetoed(rewritten):
    if uses_rtk_tsc(rewritten):  # never compact tsc through rtk: it picks the wrong TypeScript
        return True
    for tokens, _ in split_segments(tokenize(rewritten)):
        t = list(tokens)
        while t and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", t[0]):
            t.pop(0)
        if len(t) >= 2 and os.path.basename(t[0]) == "rtk":
            if t[1] in RTK_VETO or (t[1] == "git" and len(t) >= 3 and t[2] in RTK_VETO_GIT):
                return True
            # `rtk vitest` always runs `vitest run --reporter=json <args>`: a vitest SUBCOMMAND
            # (`related`, `watch`, `bench`, ...) would become a file filter and change what runs.
            if t[1] == "vitest" and RTK_VITEST_SUBCMDS & set(t[2:]):
                return True
    return False


def rtk_rewrite(cmd, wrapped=False):
    """Return (rewritten, rc) with the rtk-compacted `cmd`, or (None, None) to keep it (fail open).

    rtk's exit codes: 0 = rewritten and allowed by a permission rule of the user, 3 = rewritten, no
    allow rule (normal permission flow), 2 = a deny rule matched (no rewrite), 1 = no equivalent.
    `wrapped=True` (the command will run INSIDE safe-run.sh, whose own command line passes the
    permission rules): query from a neutral cwd so the project's heavy-command deny backstop does
    not suppress the compaction.
    """
    if os.environ.get("AIX_RTK", "1") == "0" or "\n" in cmd or not shutil.which("rtk"):
        return None, None
    first = cmd.split(None, 1)[0] if cmd.strip() else ""
    if os.path.basename(first) == "rtk":
        return None, None
    try:
        r = subprocess.run(["rtk", "rewrite", cmd], capture_output=True, text=True, timeout=5,
                           cwd=tempfile.gettempdir() if wrapped else None)
        new = r.stdout.strip()
        if r.returncode not in (0, 3) or not new or new == cmd or rtk_vetoed(new):
            return None, None
        return new, r.returncode
    except Exception:
        return None, None


def out(decision, reason=None, updated=None):
    body = {"hookEventName": "PreToolUse"}
    if decision:
        body["permissionDecision"] = decision
    if reason:
        body["permissionDecisionReason"] = reason
    if updated is not None:
        body["updatedInput"] = updated
    print(json.dumps({"hookSpecificOutput": body}))


def main():
    data = json.load(sys.stdin)
    if data.get("tool_name") != "Bash":
        return
    tool_input = data.get("tool_input") or {}
    cmd = tool_input.get("command") or ""
    if not cmd.strip():
        return

    try:
        heavy, installs, safe_runs, others, background = classify(cmd)
    except Exception:  # parse failure: fail closed only if it smells heavy
        if LOOKS_HEAVY.search(cmd) and "safe-run.sh" not in cmd and "safe-run.py" not in cmd:
            out(
                "deny",
                "heavy-guard: could not parse this command and it looks heavy. Run the heavy "
                f"command alone via `{WRAPPER} -- <command>` (one at a time).",
            )
        return

    if uses_rtk_tsc(cmd):
        out(
            "deny",
            "heavy-guard: `rtk tsc` uses a global/newer TypeScript, not the project's (false TS5108 errors, nothing "
            "is really checked). Run the project's own compiler from the worktree: "
            "`node node_modules/typescript/bin/tsc --noEmit` (through safe-run.py --cwd <worktree>).",
        )
        return
    if installs:
        out(
            "deny",
            "heavy-guard: dependency installs must run ONLY through "
            "`python3 .agents/scripts/workspace-setup-deps.py <CODE> [repo ...]` (it takes the global "
            "lock itself). Do not run npm/pnpm/uv installs directly.",
        )
        return
    if data.get("agent_id") and (heavy or safe_runs):
        out(
            "deny",
            "heavy-guard: sub-agents must NOT run heavy commands (builds, tests, tsc, ruff, "
            "docker build). Do not retry: report the exact command in your final answer and let "
            "the orchestrator run it (one at a time, through safe-run.sh).",
        )
        return
    if not heavy:
        if not safe_runs:  # already-wrapped commands are left alone
            new, rc = rtk_rewrite(cmd)
            if new:
                updated = dict(tool_input)
                updated["command"] = new
                # rc 0: the user's own allow rule matched the original -> keep it allowed;
                # rc 3: no decision, so the normal permission flow (prompt/rules) applies.
                out("allow" if rc == 0 else None, "RTK auto-rewrite", updated)
        return
    if safe_runs:
        out(
            "deny",
            "heavy-guard: do not mix a safe-run.sh call with another heavy command. Run each "
            "heavy command in its OWN Bash call, one at a time.",
        )
        return
    if background:
        out(
            "deny",
            "heavy-guard: do not background (&) a heavy command; it would escape the safe-run "
            "lock. Run it in the foreground through safe-run.sh.",
        )
        return
    extra = sorted({o for o in others if o not in AUX_OK})
    if extra:
        out(
            "deny",
            "heavy-guard: heavy command mixed with other commands (" + ", ".join(extra) + "). "
            f"Run the heavy command ALONE (optionally `cd <dir> &&` first) so it can be wrapped: "
            f"`{WRAPPER} --cwd <dir> -- <command>`; run the other commands in separate calls.",
        )
        return

    updated = dict(tool_input)
    inner = rtk_rewrite(cmd, wrapped=True)[0] or cmd
    updated["command"] = f"{WRAPPER} --timeout {SAFE_RUN_TIMEOUT} -- sh -c {shlex.quote(inner)}"
    updated["timeout"] = BASH_TOOL_TIMEOUT_MS
    out("allow", "heavy-guard: routed through safe-run.py (read the VERDICT line)", updated)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # malformed hook input: report, do not block unrelated work
        print(f"heavy-guard internal error: {exc}", file=sys.stderr)
        sys.exit(0)
