# Grafana Tempo over OTLP

Tempo accepts OTLP over HTTP on port 4318 when its distributor is configured with the `otlp`
receiver.

## Minimal receiver config

```yaml
distributor:
  receivers:
    otlp:
      protocols:
        http:
          endpoint: 0.0.0.0:4318
```

Run Tempo with that config, pinning the image tag you have tested.

## Point Huf at it

As with Jaeger, the endpoint must resolve to a public address (loopback and private ranges are
rejected). Set:

- `otel_enabled` = on
- `otel_endpoint` = `https://<public-name>/v1/traces` (a TLS reverse proxy in front of port 4318 is
  the usual setup)
- `otel_headers` = empty, unless the proxy or a multi-tenant Tempo needs `X-Scope-OrgID=<tenant>`

Then follow the checks in [README.md](README.md#checking-that-it-works). In Grafana, select the
Tempo data source and search by `service.name = huf`.

## Notes

- Tempo stores spans as received. Use its retention settings to bound how long prompts (if
  captured) are kept.
- For multi-tenant Tempo, the `X-Scope-OrgID` header routes traces to one tenant. Store it in
  `otel_headers` as a Password value.

## Verification status

Not yet checked against a running Tempo in this repository. Record the Tempo version and the result
when you verify it.
