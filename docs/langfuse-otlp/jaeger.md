# Jaeger over OTLP

Jaeger v2 and later (all-in-one image) accept OTLP over HTTP on port 4318.

## Run a collector

```bash
docker run --rm -d --name jaeger \
  -p 16686:16686 -p 4318:4318 \
  jaegertracing/jaeger:<tested-tag>
```

Pin the image tag you have tested (the tag is a placeholder here). The UI is on `http://<host>:16686`.

## Point Huf at it

Huf refuses loopback and private addresses, so `http://127.0.0.1:4318` is rejected by design.
Put Jaeger on a host that resolves to a public address, or front it with a reverse proxy that has a
public name and TLS, then set:

- `otel_enabled` = on
- `otel_endpoint` = `https://<public-name>/v1/traces`
- `otel_headers` = empty, unless your proxy requires a header (then `Name=value`)

Then follow the checks in [README.md](README.md#checking-that-it-works). Search Jaeger for service
`huf`.

## Notes

- Jaeger shows GenAI attributes (`gen_ai.request.model`, `gen_ai.usage.*`) as span tags.
- Content is absent unless `otel_capture_content` is on.
- Jaeger does not store data beyond its configured backend (in-memory for the all-in-one image).
  Restarting the container drops traces.

## Verification status

Not yet checked against a running Jaeger in this repository. Record the image tag and the result
when you verify it.
