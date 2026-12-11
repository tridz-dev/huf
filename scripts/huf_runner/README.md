# huf_runner

Reference HUF Runner. See `docs/runner.md` for protocol, config and limits.

```
export HUF_URL=https://huf.example.com HUF_RUNNER_TOKEN=<token_id>.<secret>
python -m huf_runner            # run from the scripts/ directory
python -m huf_runner --stream   # use the streaming model proxy endpoint
python -m pytest scripts/huf_runner/tests -q
```

Model calls go through the HUF model proxy (`model_completion` / `model_stream`), so the runner
holds no provider key and does not request a key lease. `--raw-key-lease` (or
`HUF_RUNNER_RAW_KEY_LEASE=1`) restores the discouraged direct-to-provider path and also needs the
pool's Allow Raw Provider Key Lease switch.
