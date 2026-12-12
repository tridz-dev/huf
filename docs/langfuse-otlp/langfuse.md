# Langfuse over OTLP

Langfuse accepts OpenTelemetry traces at `<host>/api/public/otel/v1/traces` and authenticates with
HTTP Basic auth built from a project's public and secret keys. Huf needs no Langfuse SDK.

## 1. Get the keys

In Langfuse, open the project settings and create an API key pair. The public key starts with
`pk-lf-` and the secret key with `sk-lf-`. Note the host: `https://cloud.langfuse.com` for EU
cloud, `https://us.cloud.langfuse.com` for US cloud, or your self-hosted URL (it must be `https`).

## 2. Apply the preset

The preset builds the endpoint and the Basic-auth header and writes them to Agent Settings. The
secret goes into the Password field only and is never printed.

```bash
cd ~/frappe/benches/<bench>
bench --site <site> execute huf.ai.observability.otel_export.apply_langfuse_preset \
  --kwargs "{'public_key': 'pk-lf-...', 'secret_key': 'sk-lf-...', 'host': 'https://cloud.langfuse.com'}"
```

The call sets `otel_enabled`, `otel_endpoint` (`<host>/api/public/otel/v1/traces`) and the
encrypted `otel_headers`. It returns `{"status": "ok", ...}` with the headers masked. Use the
Agent Settings form to adjust `otel_sample_rate` and `otel_capture_content`.

To inspect the values without the key pair, run `langfuse_preset` from a shell with the same
arguments. It returns the endpoint and a header string, and it does not write anything.

## 3. What Langfuse shows

When the endpoint path is a Langfuse OTLP path, Huf adds these hints to every span:

- `langfuse.observation.type`: `generation` for LLM calls, `agent` for agent runs, `tool` for tool
  and MCP calls, `retriever` for knowledge retrieval, `span` otherwise.
- `langfuse.session.id`: the flow run, or else the agent run, so one run groups together.

The standard `gen_ai.*` and `huf.*` attributes are still sent.

## 4. Content and privacy

Langfuse stores whatever the exporter sends. With `otel_capture_content` off, prompts and tool
payloads are removed before export, so Langfuse sees metadata, token counts and timings only. With
it on, Langfuse stores prompts, completions and tool arguments. Check that this is permitted for
the project, and restrict Langfuse project access to people who may see it.

## 5. Rotating keys

Create a new key pair in Langfuse, re-run `apply_langfuse_preset` with the new keys, then revoke the
old pair. Export uses the stored header on each batch, so no restart is needed.

## Troubleshooting

- `endpoint_rejected` in the Error Log: the host resolved to a private or loopback address, or it
  is not `https`. Self-hosted Langfuse must be reachable on a public name.
- `error` with HTTP 401 or 403 in the collector log: the key pair is wrong or belongs to another
  project. Check the `pk-lf-`/`sk-lf-` pair and the host region.
- Traces arrive but without inputs or outputs: `otel_capture_content` is off. This is the default.
