"""Regression test for the AIX workspace tooling (run: python3 -I .agents/tests/kdb/test_heavy_guard_subagents.py). Uses throwaway trees under /tmp."""
import json, subprocess, sys

from pathlib import Path
G = str(Path(__file__).resolve().parents[2] / "scripts" / "heavy-guard.py")


def run(cmd, agent):
    data = {"tool_name": "Bash", "tool_input": {"command": cmd}}
    if agent:
        data.update({"agent_id": "a123", "agent_type": "explorer"})
    r = subprocess.run(["python3", "-I", G], input=json.dumps(data), capture_output=True, text=True)
    if not r.stdout.strip():
        return "none"
    h = json.loads(r.stdout)["hookSpecificOutput"]
    if h.get("permissionDecision") == "deny":
        return "deny"
    return "wrapped" if "safe-run.sh" in (h.get("updatedInput") or {}).get("command", "") else "rtk"


cases = [
    # (command, from_subagent, expected)
    ("npm test", False, "wrapped"), ("npm test", True, "deny"),
    ("npx tsc --noEmit", True, "deny"), ("pytest tests/x.py", True, "deny"),
    (".agents/scripts/safe-run.sh -- npm test", False, "none"),
    (".agents/scripts/safe-run.sh -- npm test", True, "deny"),
    ("git status", True, "rtk"), ("git -C wt log --oneline -3", True, "rtk"),
    ("ls -la", True, "rtk"), ("node -v", True, "none"),
]
bad = 0
for c, a, exp in cases:
    got = run(c, a)
    bad += got != exp
    print("OK  " if got == exp else "FAIL", f"{got:8}", "subagent" if a else "main    ", "|", c)
print("failures:", bad)
sys.exit(1 if bad else 0)
