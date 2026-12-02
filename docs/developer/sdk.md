# Python SDK (`huf-sdk`)

```python
from huf_sdk import Huf

huf = Huf("https://my.site", api_key="...")   # or HUF_SITE / HUF_API_KEY
run = huf.responses.create("my-agent", "hello")
for ev in huf.responses.stream("my-agent", "hi"):
    print(ev.get("delta", ""), end="")
huf.runs.cancel(run.id)
```

`AsyncHuf` offers the same surface. Features: retry with backoff on 429/5xx (honours `Retry-After`),
automatic `Idempotency-Key` on POST reused across retries, typed errors and SSE events, cursor iterators,
API major compatibility check.

Models are generated from the OpenAPI snapshot: `sdk/python/scripts/gen.sh` (and `--check` in CI).

## TypeScript

`@huf/sdk` in `sdk/typescript` is a thin fetch client with SSE, typed from the same snapshot (`npm run generate`).

## Releases

Tags drive publishing through `.github/workflows/sdk.yml`:

- `sdk-python-vX.Y.Z` publishes `huf-sdk` to PyPI
- `sdk-cli-vX.Y.Z` publishes `huf-cli` to PyPI

The tag version must equal `__version__` in the package (`huf_sdk/_version.py`, `huf_cli/_version.py`) or the release job fails.
Publishing uses PyPI trusted publishing (OIDC); no tokens are stored.
