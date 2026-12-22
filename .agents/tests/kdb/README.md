# kdb / hook regression tests

Throwaway trees under `/tmp`; they never touch the real DB or ticket folders.

| file | covers |
|---|---|
| `test_transfer.py` | create/close/reopen/state, fake tickets (ClickUp guard, excluded from export), export-zip / import-zip merge |
| `test_knowledge.py` | general knowledge: extract-text (vtt/docx), knowledge-add + dedup, mentions, list/search, export/import flags (`--include-knowledge`, `--knowledge-only`, `--no-raw`) |
| `test_store.py` | create (DB-only), byte-identical `get`, revisions, `put`, export, `sync-run`, browse skills' engine, backup, schema upgrade |
| `test_stress.py` | 12 concurrent sessions, stale-edit refusal, concurrent creates, `kill -9` mid-create |
| `test_corruption.py` | damaged file, desynchronised search index, backup while writing, restore |
| `test_hooks.py` | SessionStart banner/health + guard against markdown in ticket folders |
| `test_heavy_guard.py`, `test_heavy_guard_subagents.py` | heavy-command guard + rtk rewriting + sub-agent rule |

Run one: `python3 -I .agents/tests/kdb/test_store.py` (exit 0 = all passed).
