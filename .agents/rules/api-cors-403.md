---
trigger: when adding an endpoint, a presigned URL, or any client-sent custom header
---

# API / CORS / 403 — validate the browser path, not just curl

A recurring failure: a new endpoint "works" via Swagger/curl but the browser gets **403** (or a
silent CORS block). The root cause is almost always one of the four items below, and the fix is
rarely written down, so the next ticket repeats it. Check ALL of them before shipping.

## 1. CORS allowlist (app-api)

`app-api/src/main.ts` → `enableCors.allowedHeaders`. Every **custom** header the browser sends must
be listed there. Precedent: `If-Match` (PMO optimistic edits) was missing from the allowlist and the
browser blocked every write after the preflight (commit `1e369e7a`). `Content-Type`, `Authorization`,
`x-tenant-slug` etc. are already allowed.

## 2. Presigned-URL signed headers

A presigned PUT/GET signs the headers present on the command (e.g. `Content-Type`, `If-None-Match`,
`If-Match`). The browser MUST send **exactly** those headers with the same values, or S3 replies
`SignatureDoesNotMatch` (403).

- Prefer signing **only `Content-Type`**.
- Avoid conditional headers (`If-None-Match`, `If-Match`) on a presigned URL unless the client echoes
  them. If you need idempotency, use a content-addressed key + a server-side `headObject` check
  instead of `If-None-Match`.
- The working reference is the vectorstore upload client (`web-ui/components/aix-v3/vectorstore/api.ts`):
  a plain PUT with `Content-Type` + `mode: "cors"`, no conditional headers.

## 3. S3 bucket CORS (infra, not in the repo)

A direct-to-S3 browser upload additionally needs the **bucket CORS** to allow the method (`PUT`,
`GET`) and the request headers from the app origin. Coordinate with infra; this is not versioned in
the code repos.

## 4. Exposed response headers

Any response header the client reads cross-origin must be in `enableCors.exposedHeaders`
(e.g. `ETag`, `Content-Disposition`).

## Rules

- **Validate in the browser** (real preflight + request), not only curl/Swagger.
- On a 403, distinguish: `SignatureDoesNotMatch` (signed-header mismatch, item 2) vs CORS/preflight
  (items 1/3) vs `AccessDenied` (bucket policy/credentials).
- **Never add a conditional header to a presign unless the client sends it.**
- Record the fix in the ticket/plan so the next endpoint does not repeat the same 403.
