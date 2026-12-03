# Reference HUF Runner (T01-PR9)

`scripts/huf_runner/` is a standalone process that runs the model loop for a run using only the
runner API (`huf.api.runner.*`, PR7/PR8). It has no database or Redis access and never imports
`frappe` or `huf` (a unit test enforces this). It is opt-in: nothing changes unless a site sets
`huf_runner_api_enabled=1` and a Runtime Pool is listed in `huf_runner_pools`.

## Run it

1. On the site: `huf_runner_api_enabled=1`, `huf_runner_pools=["<pool>"]`, and for provider keys
   `huf_runner_credential_lease=1` and tick **Allow Raw Provider Key Lease** on the Runtime Pool
   (off by default; see the limitation below).
2. Create a runner (admin): `huf.api.runner.create_runner(runner_name, pool)`; the token
   (`<token_id>.<secret>`) is shown once.
3. Start it:

```
export HUF_URL=https://huf.example.com
export HUF_RUNNER_TOKEN=<token_id>.<secret>
cd scripts && python -m huf_runner [--concurrency 2] [--model-prefix openai/] [--api-base URL]
```

Container: `docker build -f scripts/huf_runner/Dockerfile -t huf-runner .` (non-root, uid 10001).

Config is env-first. The token is only read from `HUF_RUNNER_TOKEN` (no CLI flag, so it stays
out of process listings). TLS is required; `--insecure-dev` allows plain `http://` for local
development only.

## What it does

- `register` (capabilities: `max_concurrency`), then a heartbeat thread every 15 s.
- `claim_job` long-polls (10 s) for up to the free concurrency slots.
- Per job: a lease thread calls `renew_lease` at about a third of the TTL, rotates the lease token
  and watches `cancel_requested`; `LeaseFenced` (409) makes the runner abandon the run without
  calling `complete` (HUF requeues it).
- Loop: `lease_credential` is requested every model turn (the key is short-lived and never
  stored or logged), litellm is called, tool calls are proxied to HUF with `request_tool`
  (deterministic `call_id` = the model's tool-call id, so a replay after a crash returns the stored
  result and does not repeat the side effect). `approval_required` is polled until a reviewer decides.
- Events (`run.started`, `assistant.message`, `tool.requested`, `tool.result`, `run.error`) are posted
  in contiguous-seq batches (<= 100) with idempotency key `<run>:<attempt>:<first seq>`.
- `complete` sends the result and summed usage; HUF computes cost with `cost_calculator`, the same
  path as the worker, so cost matches for equal token counts.
- SIGINT/SIGTERM stop claiming and let in-flight runs finish. A crash leaves the lease to expire.

## Differences from the in-worker loop (unsupported on purpose)

- No UI token streaming; prompt-cache options (`local_only`) are ignored; memory extraction runs in
  HUF after `complete`.
- Every manifest tool is proxied to HUF. Local-only tools (shell, fs) are not shipped yet.
- Runner-local provider keys are not supported; only the leased credential is used.

## Limitation: the leased credential is the provider's permanent key

`lease_credential` does not mint a scoped or expiring token. It returns the provider's permanent
API key; only the *right to ask* expires with the lease. A compromised or malicious runner can keep
the key after the lease ends. For that reason releasing it is an explicit per-pool opt-in
(`Runtime Pool.allow_raw_provider_key_lease`, default off) on top of `huf_runner_credential_lease`.
When off, `lease_credential` fails with a PermissionError that tells the runner to use the HUF model
proxy path. That proxy (HUF makes the model call on the runner's behalf, so the key never leaves
the server) is the intended safe design but is not implemented in this release; until it is, a pool
that needs the reference runner's model loop must opt in and should only contain runners you fully
trust. Every lease and every denial is audited.

Runner request signing keys are stored masked with the site encryption key (pepper), so a database
read alone no longer yields a usable signing key.
- The manifest signature is not verified by the runner: the signing key is the site secret, which a
  runner must not hold. Authenticity comes from TLS plus the signed, pool-scoped runner request.
- Model name: the runner passes the manifest `model` to litellm unchanged; use `--model-prefix`
  (e.g. `openai/`) when the provider needs a litellm prefix.

## Known gap in the plan (needs a server follow-up)

The PR6 manifest carries only `instructions_hash` / `instructions_ref` / `history_ref`, and no
endpoint serves the system prompt, the user prompt or history. The loop therefore reads the
conversation from `manifest.context.inline_messages` and fails the run with a clear error when it
is empty. The server must populate `inline_messages` (instructions + prompt + history) before the
runner can serve real agents end to end; the bench test injects them. Tracked for the PR12 prerequisites.

## Tests

- `python -m pytest scripts/huf_runner/tests -q` (fake API, no bench).
- Bench: `bench --site <site> run-tests --module huf.ai.runtime.tests.test_runner_reference_e2e`.

## Isolation of sandboxed code

Untrusted execution profiles can run under gVisor (`huf_docker_untrusted_runtime`)
or the opt-in `microvm` provider (Kata). Both fail closed when the runtime is
missing. See "Untrusted hardening: gVisor and microVM" in
`docs/adr/0002-distributed-runtime.md` for configuration, what is verified and
what is not.
