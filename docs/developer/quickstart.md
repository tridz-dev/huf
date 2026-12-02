# Developer quickstart

The Huf public developer API lives under `/huf/api/v1` on your site. Authenticate with an API key sent as `X-Huf-Api-Key` (see [auth-matrix](auth-matrix.md)).

## 1. Check connectivity

```bash
curl -s https://my.site/huf/api/v1/ping
curl -s -H "X-Huf-Api-Key: $HUF_API_KEY" https://my.site/huf/api/v1/me
```

`/me` returns the calling principal, `api_version` and feature flags.

## 2. Run an agent

```bash
curl -s -X POST https://my.site/huf/api/v1/responses \
  -H "X-Huf-Api-Key: $HUF_API_KEY" -H "Idempotency-Key: $(uuidgen)" \
  -H "Content-Type: application/json" \
  -d '{"agent": "my-agent", "input": "hello"}'
```

Poll `GET /huf/api/v1/runs/{run_id}` or stream `GET /huf/api/v1/runs/{run_id}/events` (SSE).

## 3. Use a client

- Python: `pip install huf-sdk` ([sdk](sdk.md))
- CLI: `pip install huf-cli` ([cli](cli.md))
- TypeScript: `@huf/sdk` (see `sdk/typescript/README.md`)
- Postman-style: the Bruno collection in `api-docs/bruno/huf_apis/v1`.

Every response carries `X-Huf-Api-Version`. The machine-readable contract is `GET /huf/api/v1/openapi.json`.
