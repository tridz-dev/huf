# Exporting Huf traces over OTLP (Langfuse, Jaeger, Tempo)

Huf can export its `Agent Trace Span` rows to any OpenTelemetry collector that accepts OTLP over
HTTP. The exporter is **off by default** and runs only in a background job, so a slow or broken
collector never affects agent runs.

This guide covers the operator side. The exporter itself is described in
`huf/ai/observability/otel_export.py`.

| Backend | Guide | Notes |
|---|---|---|
| Langfuse (cloud or self-hosted) | [langfuse.md](langfuse.md) | Preset available; adds `langfuse.*` hints automatically |
| Grafana Tempo | [tempo.md](tempo.md) | Plain OTLP, GenAI attributes shown as span attributes |
| Jaeger (all-in-one, v2 or later) | [jaeger.md](jaeger.md) | Plain OTLP, for local-style trace inspection |

## Before you turn it on

1. **Content capture is off by default.** Prompts, tool arguments and results, SSH commands and
   knowledge queries are dropped before they leave Huf. Turning on `otel_capture_content` sends
   that content to the collector, and for Langfuse it is stored in Langfuse and visible to
   everyone with project access. Only enable it when the collector and its viewers are allowed to
   see that content, and say so in your data-handling notes.
2. **Egress is restricted.** The endpoint must be `http(s)`, must not embed credentials, and must
   resolve only to public addresses. Loopback, private (RFC1918), link-local, reserved and cloud
   metadata addresses are rejected, and so are `localhost`, `*.local` and `*.internal` names. A
   collector running on the same host as the bench therefore needs a public or routable name (or
   a reverse proxy on a public address). This is deliberate: it stops the exporter from being used
   to reach internal services.
3. **Secrets are stored as Password fields.** The `otel_headers` value carries credentials. Huf
   masks header values in logs. Do not paste keys into chat, tickets or commit messages.
4. **Dependencies are optional.** Install the extra with `pip install huf[otel]` (it provides
   `opentelemetry-sdk` and `opentelemetry-exporter-otlp-proto-http`). Without them the export job
   logs once and does nothing.

## Settings

| Agent Settings field | Purpose |
|---|---|
| `otel_enabled` | Master switch (default off). |
| `otel_endpoint` | OTLP/HTTP traces URL, for example `https://collector.example.com:4318/v1/traces`. A bare base URL gets `/v1/traces` appended. |
| `otel_headers` | Password. Comma-separated `key=value` pairs, or a JSON object. |
| `otel_sample_rate` | 0.0 to 1.0. Error and cancelled spans are always kept. Sampling is decided per trace so traces stay whole. |
| `otel_capture_content` | Default off. See the content warning above. |

Export is at-least-once. A span is marked exported only after the collector accepts its batch, and
failed batches back off exponentially (30 seconds, doubling, capped at one hour).

## Checking that it works

- Enable the switch, run one agent or flow, then wait for the scheduler (or run the job once).
- Confirm the newest `Agent Trace Span` rows have `exported_at` set.
- In the backend, search for a trace whose `service.name` is `huf`.
- If nothing arrives, check the Error Log for `Huf OTLP endpoint rejected`, `Huf OTLP export failed`
  or `Huf OTLP unavailable`. The job status is returned as `endpoint_rejected`, `error`,
  `unavailable`, `backoff`, `idle` or `ok`.

## Verification status

The Langfuse preset and the `langfuse.*` hints are covered by unit tests (endpoint, header encoding,
key validation, observation type mapping, content redaction). They have **not yet been checked
against a live Langfuse instance** in this repository. Run the check above against your instance
before relying on it, and record the result in the release notes.
