# API v1 reference and versioning policy

Base path: `/huf/api/v1`. The authoritative spec is `GET /huf/api/v1/openapi.json`
(committed snapshot: `huf/api/v1/tests/openapi_snapshot.json`).

## Resources

| Area | Paths |
| --- | --- |
| Identity | `/ping`, `/me`, `/auth/device/*` |
| Execution | `/responses`, `/runs`, `/runs/{run_id}`, `/runs/{run_id}/events`, `/runs/{run_id}/cancel`, `/runs/{run_id}/resume` |
| Conversations | `/conversations`, `/conversations/{conversation_id}/messages` |
| Catalogue | `/agents`, `/flows`, `/procedures`, `/skills`, `/tools`, `/providers`, `/gateways`, `/mcp-servers` |
| Knowledge | `/knowledge/sources`, `/knowledge/sources/{source_id}/imports`, `/knowledge/sources/{source_id}/search`, `/knowledge/imports/{import_id}` |
| Monitoring | `/monitoring/health`, `/monitoring/failed-runs` |

## Conventions

- Auth: `X-Huf-Api-Key`; scopes gate each route (403 envelope when missing).
- POST accepts `Idempotency-Key`; replays return the original result.
- Lists are cursor-paginated (`limit`, `cursor`).
- Errors use a single envelope; 429 includes `Retry-After`.

## Versioning policy

1. v1 is **additive-only**: new routes, optional request fields, new response fields and new enum values may appear. Clients must ignore unknown fields.
2. Removing or renaming a route/field, changing a type, tightening validation or changing semantics is **breaking** and ships only in a new major (`/huf/api/v2`). v1 stays served alongside.
3. Retiring a v1 route first emits `Deprecation: true`, a `Sunset` HTTP-date and a `Link: <docs>; rel="deprecation"` header (see `deprecation_headers` in `huf/api/v1/responses.py`) for at least 6 months.
4. Every response carries `X-Huf-Api-Version`; SDKs check the major.
5. SDK majors track the API major (`huf-sdk` 0.x/1.x = API v1). The OpenAPI snapshot test fails CI on any unreviewed contract change.
