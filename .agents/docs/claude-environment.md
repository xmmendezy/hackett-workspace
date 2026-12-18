# Claude Code environment facts

Verified behaviour of Claude Code in this organization (Claude Code 2.1.x). Re-verify after a major update.

- **Org-managed settings** (`~/.claude/remote-settings.json`, not editable) set the model allowlist (`claude-sonnet-5-5`,
  `claude-opus-5-5`, `claude-sonnet-5`, `claude-haiku-4-5`), the default model (Sonnet 5.5; a project `model` setting
  is ignored), telemetry, the managed MCPs (`websearch`, `iop`, `artifacts`, `grafana`) and a SessionStart hook.
  Haiku 5.5 and Fable are not available. Aliases resolve to old or blocked versions: use full IDs.
- **Hooks**: `PreToolUse` can rewrite a command (`updatedInput`) or deny it with a reason shown to the model, also inside
  sub-agents (input has `agent_id` / `agent_type`). `permissions.deny` is evaluated on the REWRITTEN command and cannot be
  overridden by a hook (so `--help` of heavy tools is blocked unless wrapped). Project `.claude/settings.json` hooks apply
  to a running session. A newline separates commands and heredoc bodies are data (the guard preprocesses both).
- **SessionStart** can inject `additionalContext`, sees `AIX_TICKET` and gets `session_title` for sessions named with
  `-n` / resumed by name. `$CLAUDE_ENV_FILE` exports reach Bash but not other hooks, hence the state file
  `/tmp/aix-claude-<uid>/<session_id>` read by the path guard. `claude --resume <name>` errors under `-p` for an unknown
  name; `aix` checks the project transcripts for the title first.
- **Skills**: `model:` applies only to the turn that invokes it and is overridden by the CLI `--model`. `context: fork`
  runs a sub-agent with the skill's model. A model or effort switch costs a prompt-cache miss.
- **`rtk`**: `rtk rewrite` exit codes — 0 rewritten and allowed, 3 rewritten (no allow rule), 2 deny rule matched, 1 no
  equivalent. It reads the project's `permissions.deny`, so for commands inside `safe-run.py` it is queried from a neutral
  cwd. `rtk vitest/jest/next` preserve exit codes and find local binaries. `rtk init` without `-g` only edits `CLAUDE.md`.
- **`AskUserQuestion`**: 1–4 questions, 2–4 options each, free text through "Other". Unavailable in `-p` mode.
- **Cost** (measured): most spend comes from one very long conversation (cache re-writes after pauses, 750k+ tokens). A
  normal ticket session costs about $1–3. The 1h cache cost 2x input per write (5m: 1.25x); reads are equal. The
  organization shows a per-user daily limit in `/usage`.
- **Knowledge DB**: FTS5 `porter unicode61` plus a `trigram` table for substrings; queries are quoted per term;
  secret-looking strings are masked before indexing. Stress-tested with 12 concurrent sessions and `kill -9` during
  adoption: no lost acknowledged write; a stale edit is refused with exit 6. Latent page damage is caught by the checks at
  session start and before backups. Images are plain files outside the DB (not in DB backups).
- **`safe-run`**: every process of a command carries `SAFE_RUN_ID`, so leftovers are killed on every exit path and stale
  ones of a dead run are reaped on the next lock. The command runs under `nice` and on half the CPU cores (Linux).
  `SAFE_RUN_CPUS` and `SAFE_RUN_LOG` override. Edits to a running shell script can corrupt a run in progress: write a new
  file and rename.
- **Not verified**: macOS, Windows, real Azure REST calls, a real `workspace-add-project` clone, a real `merge-only` run,
  the doctor's repair flows. Windows may lack `python3` (it has `python` / `py -3`); the working command is recorded as a
  discovery in `workspace.local.json`. Open: whether a manual `/model` overrides a skill's `model:`; whether Haiku 4.5 is
  reliable for mechanical sub-agents.
