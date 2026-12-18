"""Regression test for the AIX workspace tooling (run: python3 -I .agents/tests/kdb/test_heavy_guard.py). Uses throwaway trees under /tmp."""
import json, os, subprocess, sys

from pathlib import Path
G = str(Path(__file__).resolve().parents[2] / "scripts" / "heavy-guard.py")


def run(cmd, env=None):
    e = dict(os.environ)
    if env:
        e.update(env)
    r = subprocess.run(["python3", "-I", G], input=json.dumps(
        {"tool_name": "Bash", "tool_input": {"command": cmd, "description": "d"}}),
        capture_output=True, text=True, env=e)
    if not r.stdout.strip():
        return "none", None
    h = json.loads(r.stdout)["hookSpecificOutput"]
    ui = h.get("updatedInput")
    if ui is None:
        return h["permissionDecision"], None
    if "safe-run.sh" in ui["command"]:
        return "wrapped", ui["command"]
    return "rtk", ui["command"]


cases = [
    # heavy-guard behaviour (unchanged)
    ("npm test", "wrapped"), ("npm run build", "wrapped"),
    ("cd web-ui && npx next build 2>&1 | tail -30", "wrapped"),
    ("npx tsc --noEmit", "wrapped"), ("pytest tests/x.py", "wrapped"),
    (".venv/bin/python -m pytest tests/x.py", "wrapped"), ("bash -c 'npm run build'", "wrapped"),
    ("timeout 300 npm test", "wrapped"),
    ("npm test && git push origin fix/AIBL-1", "deny"), ("npm test &", "deny"), ("npm ci", "deny"),
    (".agents/scripts/safe-run.sh -- npm test", "none"),
    (".agents/scripts/safe-run.sh -- npm test && npm run build", "deny"),
    # newline = command separator (previously invisible)
    ("echo hi\nnpm test", "wrapped"),
    ("echo hi\nnpm test\ngit push", "deny"),
    ("git status\nnpm ci", "deny"),
    # heredoc bodies are data, not commands (previously false positives)
    ("cat > /tmp/x.md <<'EOF'\nnpm ci\nnpm test; npm run build\nEOF", "none"),
    ("git commit -m \"$(cat <<'EOF'\nfix: npm test and npm ci\nEOF\n)\"", "none"),
    ("python3 - <<'E'\nprint('npm ci')\nE", "none"),
    ("cat <<< 'npm test'", "none"),
    ("cat <<EOF\nnpm test\nEOF\nnpm run build", "deny"),  # cat is not an allowed companion
    # rtk compaction of normal commands
    ("git status", "rtk"), ("git log --oneline -5", "rtk"), ("ls -la", "rtk"),
    ("git commit -m 'fix: x'", "rtk"), ("cd web-ui && git status", "rtk"),
    # vetoed (fidelity) / no equivalent / already rtk / multi-line
    ("git diff", "none"), ("git diff --stat", "none"), ("git show HEAD", "none"),
    ("cat package.json", "none"), ("head -20 a.ts", "none"), ("grep -rn foo src", "none"),
    ("find . -name '*.ts'", "none"), ("curl -s https://x", "none"), ("jq . a.json", "none"),
    ("echo 'npm test'", "none"), ("node script.js", "none"), ("rtk git status", "none"),
    ("git status\ngit log", "none"),
    # --help / --version are never heavy
    ("npx vitest --help", "none"), ("rtk jest --help 2>&1 | head -8", "none"), ("pytest --version", "none"),
    ("npx tsc --version", "none"),
    # rtk would change what runs for vitest subcommands: keep them raw (still wrapped by safe-run)
    ("npx vitest related src/a.ts", "wrapped"), ("npx vitest --help; npx tsc --noEmit", "deny"),
]
bad = 0
for c, exp in cases:
    got, cmd = run(c)
    ok = got == exp
    bad += not ok
    print(("OK  " if ok else "FAIL"), f"{got:8}", "" if ok else f"(exp {exp})", "|",
          c.replace("\n", "\\n")[:46], "=>", (cmd or "")[-58:])
print("failures:", bad, "of", len(cases))
print("--- rtk applied INSIDE the safe-run wrapper for heavy commands:")
for c, want in [("npx tsc --noEmit", True), ("npm run build", True), ("pytest tests/x.py", True),
                ("npx next build", True), ("npx vitest related a.ts", False),
                ("npx jest --findRelatedTests a.ts --runInBand", True)]:
    kind, cmd = run(c)
    has = "sh -c 'rtk " in cmd
    ok = has == want
    print(("OK  " if ok else "BAD "), c, "=>", cmd[cmd.index("-- sh -c"):])
    bad += not ok
sys.exit(1 if bad else 0)
print("AIX_RTK=0 -> git status:", run("git status", {"AIX_RTK": "0"})[0],
      "| heavy still wrapped:", run("npm test", {"AIX_RTK": "0"})[1][-26:])
sys.exit(1 if bad else 0)
