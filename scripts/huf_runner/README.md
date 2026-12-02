# huf_runner

Reference HUF Runner (T01-PR9). See `docs/runner.md` for protocol, config and limits.

```
export HUF_URL=https://huf.example.com HUF_RUNNER_TOKEN=<token_id>.<secret>
python -m huf_runner            # run from the scripts/ directory
python -m pytest scripts/huf_runner/tests -q
```
