# Code Style Guide — TypeScript (web-ui + app-api) + Python (aix-ai-api)

## Naming

| Item | Convention | Example |
|------|-----------|---------|
| React components | `PascalCase` (`.tsx`) | `SelectOpportunityModal`, `BrandHeader` |
| Types/interfaces (web-ui) | `PascalCase` | `Opportunity`, `UpdateOpportunityRequest` |
| DTOs/classes (app-api) | `PascalCase` + `Dto` suffix | `UpdateOpportunityDto` |
| Functions, methods, variables | `camelCase` | `handleRename`, `canSubmit` |
| Constants | `SCREAMING_SNAKE_CASE` | `API_ENDPOINTS`, `PAGE_SIZE` |
| React hooks | `useX` | `usePermissionCheck` |
| Frontend files | `kebab-case` | `select-opportunity-modal.tsx` |
| Backend files | `kebab-case` + suffix | `opportunities.controller.ts` |
| MongoDB fields | `snake_case` | `created_at`, `tenant_id` |

## React / Next.js (web-ui)

- JSX components in `.tsx`. Pages under `app/(v3)/`.
- `"use client"` in components with state/effects/handlers.
- Hook rules: explicit deps; never `setState` during render.
- **RTK Query**: queries declare `providesTags`; mutations declare correct `invalidatesTags`.
  Prefer tag invalidation over manual `refetch()`. Use `.unwrap()` to surface errors.
- State: RTK for server state; `useState`/`useReducer` for local UI state. Do not add state
  libraries without justification.
- **v3 modals**: z-`[60]` + internal views (`renderCreateForm`, `renderRenameForm`, ...).
  Do NOT nest shadcn `Dialog` (z-50) inside them — it gets covered.
- RBAC: gate UI actions with `usePermissionCheck("<permission>")`; new permissions go first in
  `lib/rbac/permission-catalog.ts`.

## NestJS (app-api)

- Feature modules: controller → service → DTO → schema (see `app-api/CLAUDE.md`).
- DTOs with `class-validator` (`@IsString`, `@IsOptional`, ...) + `@ApiProperty` for Swagger.
- Nest HTTP exceptions (`NotFoundException`, `BadRequestException`, `ConflictException`).
- Data layer: `data/` classes (repository-like) over Mongoose.
- Auth: `ClerkAuthGuard`; RBAC with guards; tenant scope via `@TenantId()` (JWT `org_slug`).

## Python — FastAPI (aix-ai-api)

- **Naming**: files/modules `snake_case` (`.py`); functions/variables `snake_case`; classes
  `PascalCase`; constants `SCREAMING_SNAKE_CASE`.
- **Strict layering**: `routers → services → modules → global_utils`. Routers are thin (HTTP +
  Pydantic validation only), services hold orchestration, modules hold domain logic,
  `global_utils` holds infrastructure (S3, config).
- **Pydantic models** for all I/O; typed signatures.
- **FORBIDDEN**: `# noqa`, `# type: ignore`, new `per-file-ignores` in `pyproject.toml`.
- **Imports**: stdlib → third-party → internal (`from <module> ...`, rooted at `app/`).
- **Testing**: `pytest` (specs under `tests/`, `pythonpath=app`, scoped runs only).
- **Lint gate**: `python -m ruff check app/ tests/ scripts/`.

## Error Handling

- **FORBIDDEN**: `as any`, `@ts-ignore`, `@ts-expect-error`, `// eslint-disable`, `// biome-ignore`.
- Frontend: `await mutation(...).unwrap()` in try/catch; `toast` (sonner) for user-facing
  errors; `console.error` only in error handlers (never committed debug `console.log`).
- Backend: typed Nest exceptions; never expose stack traces or internals to the client.

## Imports

Groups in this order, separated by a blank line (alphabetical within each group):
1. Core: `react`/`next/*` (web-ui) or `@nestjs/*` (app-api)
2. External libraries (lucide-react, sonner, mongoose, ...)
3. Internal: `@/...` (web-ui alias) or `./...` / `src/...` (app-api)

## Path Aliases

| Repo | Alias | Resolves to |
|------|-------|------------|
| web-ui | `@/*` | root `web-ui/` (tsconfig paths) |
| app-api | `src/*` (jest) / `tsconfig-paths` | root `app-api/src` |
| aix-ai-api | imports rooted at `app/` (pytest `pythonpath=app`) | `aix-ai-api/app` |

## Documentation

- JSDoc on public utilities and non-obvious logic (`/** ... */`).
- Comments explain "why", not "what".

## Testing

- web-ui: `vitest` with `environment: "node"` — pure helpers/logic only (NO jsdom/testing-library;
  components have no test infra). Do not write component tests with the current config.
- app-api: `jest`, `*.spec.ts` specs next to the source (`npm test`).
- aix-ai-api: `pytest` (specs under `tests/`, pythonpath=app); run only the scoped
  specs, never the full suite.

## Tool Usage

- Use relative paths from the workspace root in tool calls. Never absolute paths like
  `/Volumes/...`. Exception: files outside the workspace.
- `rtk <cmd>` for compact output of long commands (see `.agents/rules/agent-rtk.md`).

## Complexity

- Guideline: ~250 LOC max per component/file. If exceeded, refactor into subcomponents/helpers
  (respecting the scope of the current ticket).
