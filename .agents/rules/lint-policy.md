# Lint Policy — No Ignores Allowed

To maintain the highest code quality and safety, the following rules MUST be followed:

1. **NO INLINE SUPPRESSIONS**: the use of any inline lint suppression is STRICTLY PROHIBITED:
   - TypeScript/TSX: `@ts-ignore`, `@ts-expect-error`, `as any`, `// eslint-disable`,
     `// eslint-disable-next-line`, `// biome-ignore`, `// prettier-ignore` (except explicitly
     approved cases).
   - Python: `# noqa`, `# type: ignore`, `# pyright: ignore`.

2. **ROOT EXCLUSION**: for generated files that cannot be fixed, exclude them at the config
   level (`.eslintignore`, `tsconfig` `exclude`, glob patterns), never with inline suppression.

3. **FIX, DON'T IGNORE**: if the linter or `tsc` warns, resolve the root cause. Never suppress.

4. **TSC STRICT**: `strict: true` (web-ui). Files modified by a task must compile with zero
   errors. ⚠️ The repo has PRE-EXISTING errors in unrelated legacy files
   (`src/repositories/json/*`, `src/services/*`, `utils/mermaid*`, `utils/ai-insights.ts`, ...):
   fixing them is not required in the same PR, but introducing new errors is not allowed.

5. **NO `as any` / `@ts-ignore`**: see `code-style-guide.md`. Only allowed in `tests` if the
   library requires it, with a justifying comment.

6. **PYTHON (aix-ai-api)**: ruff is the lint gate
   (`python -m ruff check app/ tests/ scripts/`). NO new `per-file-ignores` entries in
   `pyproject.toml` — fix the code, don't suppress. mypy is a tracked follow-up (not configured
   yet).
