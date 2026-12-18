# Plan: <Title>

**Ticket:** <ticket title>
**Requested by:** <requested-by>
**Affected URL:** <affected URL>
**Created:** <YYYY-MM-DD HH:MM>

## 1. Objective

<What the feature does, for whom, and from where (entry points).>

## 2. Analysis findings (do not reinvent)

<Table of what ALREADY EXISTS vs. what must be built, with real `file:line` references.
Mark the files to modify.>

| Layer | Status | Location |
|---|---|---|
| <layer> | ✅ Exists / ❌ Missing | <real path:line> |
| Target file | ❌ File to modify | <real path> |

<Reference pattern (how the same thing is done elsewhere): real file + line ranges.>

## 3. Design decisions

1. <Decision with rationale (scope, reuse, pattern chosen).>
2. <...>
3. <Out-of-scope decisions.>

## 4. Files to modify

<Exact paths, with a short description of the change in each. ONE table row per file.>

## 5. Implementation details

<Code sketches: imports, state, handlers, views/components, key snippets.>

## 6. Why automatic refresh works

<When RTK is involved: `providesTags` / `invalidatesTags` relationship that makes the UI
refresh automatically — no manual `refetch()`.>

## 7. Verification (mandatory before considering it done)

1. **Types/compilation:** `cd <repo> && npx tsc --noEmit` (or the repo's typecheck/lint).
2. **Manual — <entry point 1>:** steps per the affected URL.
3. **Manual — <entry point 2>:** repeat from the other entry point (if any).
4. **Permissions:** test with a user WITHOUT the relevant permission (UI element must NOT appear).
5. **Regression:** the existing flows must keep working (navigation, create, close).

## 8. Out of scope (DO NOT do)

- ❌ <explicitly out-of-scope item>
- ❌ <...>

## 9. Change summary

| File | Change |
|---|---|
| <path> | <what changes> |

**Estimate:** ~<N> lines in <N> file(s). <Risk assessment: low/medium/high + why>.