---
trigger: when creating scripts or migrations in app-api
---

# Scripts Pattern — Two-Part (Local CLI + Server Endpoint)

> **Scope: `app-api` only.** For scripts in `aix-ai-api`, follow that repo's own `.claude/rules/` and `scripts/` conventions (Python/FastAPI), NOT this two-part NestJS pattern.

We do NOT have direct network access to resources (MongoDB/DocumentDB, etc.) from local
machines. Any script that touches resources MUST be implemented in two parts:

## Authentication (NEW code vs. pre-existing XT migration code)

- **NEW code/scripts (and future new code)** MUST authenticate with the **single**
  `SCRIPT_API_KEY` (env var `SCRIPT_API_KEY`, with the hardcoded fallback
  `SCRIPT_API_KEY_FALLBACK` in `app-api/src/opportunity-access/script-key.constants.ts`).
  Do NOT introduce per-feature API keys for new work.
- **Pre-existing XT migration code** (`migrate-files-*`, `migrate-opportunity-*`,
  `scripts/cli/commands/shared.ts`, `src/api/v3/xt/migration/migration-key.guard.ts`,
  `migration.constants.ts`) KEEPS `XT_MIGRATION_API_KEY` / `MIGRATION_KEY_FALLBACK` and
  MUST NOT be retrofitted to `SCRIPT_API_KEY`.
- Currently the ONLY new script using `SCRIPT_API_KEY` is
  `grant-view-all-opportunities` (AIBL-99); its server endpoint
  (`opportunity-access-migrations.controller.ts`) is guarded by `ScriptKeyGuard`
  (`src/opportunity-access/script-key.guard.ts`).
- Local part: resolve the key via the shared helper `resolveApiKey(flagVal, envName, fallback)`
  in `app-api/scripts/cli/commands/shared.ts` and send it in the `x-api-key` header. New
  commands must pass their fallback explicitly (e.g.
  `resolveApiKey(flagVal, 'SCRIPT_API_KEY', SCRIPT_API_KEY_FALLBACK)`) because `shared.ts`'s
  default fallback is the XT `MIGRATION_KEY_FALLBACK`.
- Server part: the guard on the endpoint validates the `x-api-key` header against the same
  key the CLI used — `ScriptKeyGuard` for new code, `MigrationKeyGuard` for XT code.

1. **Server part (runs where the resources live):** a NestJS endpoint in `app-api` that
   performs the actual work.
   - NEW endpoints: guard with `@UseGuards(ScriptKeyGuard)`
     (`src/opportunity-access/script-key.guard.ts`), which validates the `x-api-key` header
     against `SCRIPT_API_KEY` (see Authentication above).
   - Pre-existing XT endpoints: keep `@RequireMigrationKey()`
     (`src/api/v3/xt/migration/require-migration-key.decorator.ts` → `migration-key.guard.ts`),
     which validates against `XT_MIGRATION_API_KEY`. Do NOT change them.
   - Make it **idempotent** and support `?dryRun=true` when it mutates data.
   - Reference implementation: `src/api/v3/xt/migration/migration.controller.ts`.

2. **Local part (trigger only):** a nest-commander command in
   `app-api/scripts/cli/commands/<name>.command.ts`.
   - Extend `CommandRunner`, declare flags with `@Option`, and call the endpoint with `axios`
     using the `x-api-key` header.
   - Reuse helpers from `scripts/cli/commands/shared.ts` (`resolveV2Url`, `resolveApiKey`,
     `ensureServerUp`).
   - Register the command in `scripts/cli/migration-cli.module.ts` (`providers`).
   - Run with: `npm run xt:cli <command-name> -- --flag value` (entrypoint:
     `scripts/cli/xt.cli.ts`, npm script `xt:cli` in `package.json`).

- ❌ **FORBIDDEN:** new scripts under `app-api/scripts/*.ts` that open a direct Mongoose/DB
  connection from the local machine (the legacy `migrate-rbac-permissions.ts` style) — they
  cannot reach the database. Existing legacy scripts are grandfathered; do not add new ones.
