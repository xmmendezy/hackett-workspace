# kdb / hook regression tests

Throwaway trees under `/tmp`; they never touch the real DB or ticket folders.

| file | covers |
|---|---|
| `test_index.py` | read-only index of legacy markdown, search modes, secret masking, incremental refresh |
| `test_store.py` | adoption, byte-identical `get`, revisions, `put`, export, `sync-run`, browse skills' engine, backup, schema upgrade |
| `test_stress.py` | 12 concurrent sessions, stale-edit refusal, concurrent adoptions, `kill -9` mid-adoption |
| `test_corruption.py` | damaged file, desynchronised search index, backup while writing, restore |
| `test_hooks.py` | SessionStart adoption/banner/health + legacy-file edit guard |
| `test_heavy_guard.py`, `test_heavy_guard_subagents.py` | heavy-command guard + rtk rewriting + sub-agent rule |

Run one: `python3 -I .agents/tests/kdb/test_store.py` (exit 0 = all passed).
