# Reference HUF Runner (T01-PR9)

`scripts/huf_runner/` is a standalone process that runs the model loop for a run using only the
runner API (`huf.api.runner.*`, PR7/PR8). It has no database or Redis access and never imports
`frappe` or `huf` (a unit test enforces this). It is opt-in: nothing changes unless a site sets
`huf_runner_api_enabled=1` and a Runtime Pool is listed in `huf_runner_pools`.

## Run it

1. On the site: `huf_runner_api_enabled=1` and `huf_runner_pools=["<pool>"]`. Model calls go through
   the HUF model proxy (on by default, see below), so the runner never needs a provider key.
2. Create a runner (admin): `huf.api.runner.create_runner(runner_name, pool)`; the token
   (`<token_id>.<secret>`) is shown once.
3. Start it:

```
export HUF_URL=https://huf.example.com
export HUF_RUNNER_TOKEN=<token_id>.<secret>
cd scripts && python -m huf_runner [--concurrency 2] [--stream]
```

`--stream` (or `HUF_RUNNER_STREAM=1`) makes each model turn use `model_stream` instead of
`model_completion`. Both go through the model proxy; neither needs a provider key on the runner.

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
- Loop: each model turn calls the HUF model proxy (`model_completion`, or `model_stream` with
  `--stream`) by default, sending the run's own model (no `model` field) and only the sampling
  params the proxy accepts. The runner does not request a provider key lease unless
  `--raw-key-lease` is passed. A proxy refusal (403 model, 429 rate, budget, 502 provider) fails the
  run with the server's message; a 409 abandons the run. Tool calls are proxied to HUF with `request_tool`
  (deterministic `call_id` = the model's tool-call id, so a replay after a crash returns the stored
  result and does not repeat the side effect). `approval_required` is polled until a reviewer decides.
- `cancel_requested` on a cancel call: true for a run in flight (marker written or run finalised). For a run that already
  ended it is true only when the call settled a parked approval (the `Awaiting Approval` tool call fails and its
  confirmation expires with `reason: cancelled`, so it can no longer be approved); otherwise false.
- Events (`run.started`, `assistant.message`, `tool.requested`, `tool.result`, `run.error`) are posted
  in contiguous-seq batches (<= 100) with idempotency key `<run>:<attempt>:<first seq>`.
- `complete` sends the result and summed usage; HUF computes cost with `cost_calculator`, the same
  path as the worker, so cost matches for equal token counts.
- SIGINT/SIGTERM stop claiming and let in-flight runs finish. A crash leaves the lease to expire.

## Differences from the in-worker loop (unsupported on purpose)

- No UI token streaming; prompt-cache options (`local_only`) are ignored; memory extraction runs in
  HUF after `complete`.
- Every manifest tool is proxied to HUF. Local-only tools (shell, fs) are not shipped yet.
- Runner-local provider keys are not supported; the runner uses the model proxy (or, only with
  `--raw-key-lease` / `HUF_RUNNER_RAW_KEY_LEASE=1`, the leased key).

## Model proxy (default path)

HUF makes the provider call on the runner's behalf, so the provider key never leaves the server.

- `huf.api.runner.model_completion(run_id, lease_token, request)` returns
  `{model, message: {role, content, tool_calls}, finish_reason, usage: {input_tokens, output_tokens,
  cached_tokens, cost}}`.
- `huf.api.runner.model_stream(run_id, lease_token, request)` answers `text/event-stream` with
  `data:` frames: `{"type": "delta", "content"?, "tool_calls"?}` while tokens arrive, then one
  `{"type": "done", ...same fields as model_completion}` or `{"type": "error", "error"}`.
- `request` is `{"model"?, "messages", "tools"?, "params"?}`. `model` defaults to the run's model and
  may name another AI Model only when it is in the agent's Allowed Models (by AI Model name or model
  name). `params` accepts sampling and output controls only (`temperature`, `top_p`, `max_tokens`,
  `stop`, `seed`, `tool_choice`, `response_format`, `presence_penalty`, `frequency_penalty`,
  `parallel_tool_calls`, `reasoning_effort`); any other key, including endpoint or key overrides,
  is rejected with 422. The provider, its key and base URL always come from HUF.

Checks, in order, before the provider is called: the signed runner request (signature, nonce replay,
token, rate limit), the lease token and live lease (same run, attempt, runner and pool; not expired,
not cancelled; a lease from another pool's runner is fenced with 409), request shape and size, model
allow-list (403), run budget (AI kill switch, run deadline and spend cap, the same gates the in-worker
loop applies) and a per-run call rate (429). Streaming runs all of them before the response starts,
so these failures are ordinary HTTP errors.

Accounting: every call adds its tokens and `cost_calculator` cost to the `Agent Run` (input, output,
cached and total tokens, `cost`, `budget_spend_usd`), also for a stream the client abandons and for
a call that finishes after the lease was lost. Once a run has used the proxy, `complete` keeps these
server-side numbers and ignores the runner's reported usage.

Secrets: responses carry only the fields above, never the raw provider response. Provider errors are
reduced to the sanitised user message, with the key and anything shaped like a key or bearer token
redacted, and are raised without their cause (502). Logs record run, model, token counts and cost,
never prompts or keys.

Site config: `huf_runner_model_proxy` (default 1), `huf_runner_model_max_request_bytes` (2 MiB),
`huf_runner_model_max_messages` (500), `huf_runner_model_max_output_tokens` (16384, `max_tokens` is
clamped to it), `huf_runner_model_calls_per_min` (60 per run).

## Raw provider key lease (discouraged, compatibility only)

`lease_credential` returns the provider's permanent API key, not a scoped token; only the *right
to ask* expires with the lease, so a compromised runner can keep and reuse the key. It stays for
runners that cannot use the proxy yet, behind two switches: site config `huf_runner_credential_lease`
and the per-pool **Allow Raw Provider Key Lease** (`Runtime Pool.allow_raw_provider_key_lease`,
default off). When either is off, `lease_credential` fails with a PermissionError pointing at the
model proxy. Do not turn it on for new deployments. Every lease and every denial is audited.

The reference runner never calls `lease_credential` by default. `--raw-key-lease` (or
`HUF_RUNNER_RAW_KEY_LEASE=1`) switches it to the old path: it leases the key each turn and calls
the provider through litellm; only then do `--model-prefix` and `--api-base` apply. The key is held
in memory for the call, never logged and never put in events or results.

Runner request signing keys are stored masked with the site encryption key (pepper), so a database
read alone no longer yields a usable signing key.
- The manifest signature is not verified by the runner: the signing key is the site secret, which a
  runner must not hold. Authenticity comes from TLS plus the signed, pool-scoped runner request.
- Model name: on the proxy path HUF resolves the run's model itself. With the raw key lease the
  runner passes the manifest `model` to litellm; use `--model-prefix` (e.g. `openai/`) when the
  provider needs a litellm prefix.

## Known gap in the plan (needs a server follow-up)

The PR6 manifest carries only `instructions_hash` / `instructions_ref` / `history_ref`, and no
endpoint serves the system prompt, the user prompt or history. The loop therefore reads the
conversation from `manifest.context.inline_messages` and fails the run with a clear error when it
is empty. The server must populate `inline_messages` (instructions + prompt + history) before the
runner can serve real agents end to end; the bench test injects them. Tracked for the PR12 prerequisites.

## Tests

- `python -m pytest scripts/huf_runner/tests -q` (fake API, no bench).
- Bench: `bench --site <site> run-tests --module huf.ai.runtime.tests.test_runner_reference_e2e`
  (drives the runner through the model proxy, blocking and streaming, with the provider call scripted).
- Model proxy: `huf.ai.runtime.dispatcher.tests.test_model_request` (no site) and
  `huf.ai.runtime.dispatcher.tests.test_model_proxy` (bench).

## Isolation of sandboxed code

Untrusted execution profiles can run under gVisor (`huf_docker_untrusted_runtime`)
or the opt-in `microvm` provider (Kata). Both fail closed when the runtime is
missing. See "Untrusted hardening: gVisor and microVM" in
`docs/adr/0002-distributed-runtime.md` for configuration, what is verified and
what is not.
