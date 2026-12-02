# huf-sdk

Python client for the Huf public developer API (`/huf/api/v1`). Sync (`Huf`) and async (`AsyncHuf`).

```python
from huf_sdk import Huf

huf = Huf("https://my.site", api_key="...")          # or HUF_SITE / HUF_API_KEY
run = huf.responses.create("my-agent", "hello")
for ev in huf.responses.stream("my-agent", "hi"):
    print(ev.get("delta", ""), end="")
huf.runs.cancel(run.id)
```

Features: `X-Huf-Api-Key` auth, retry with backoff on 429/5xx and connection errors (honours `Retry-After`),
automatic `Idempotency-Key` on POST (reused across retries), typed errors, typed SSE events,
cursor-paginated iterators (`huf.runs.list(...)`), `X-Huf-Api-Version` major compatibility check.

Models in `huf_sdk/models.py` are generated from `huf/api/v1/tests/openapi_snapshot.json`:
`scripts/gen.sh` regenerates, `scripts/gen.sh --check` fails if stale (run in CI).
SDK major version tracks the API major (`v1`).
