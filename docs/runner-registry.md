# Runner registry (T01-PR7)

Dark by default: set site config `huf_runner_api_enabled=1`.

- `Runner` is bound to one `Runtime Pool` (immutable). `Runner Token` holds only `sha256(secret)`.
- Admin (`runner.manage` or System Manager): `huf.api.runner.create_runner` (token shown once),
  `rotate_token` (old tokens expire after `overlap_hours`, 0 = revoke), `revoke_runner`, `list_runners`.
- Runner calls `register`, `heartbeat`, `describe` (POST, no Frappe session) with headers
  `X-Huf-Runner-Token` (token id), `X-Huf-Timestamp` (epoch s, +-60 s), `X-Huf-Nonce`,
  `X-Huf-Signature` = hex HMAC-SHA256, key `sha256(secret)`, over
  `METHOD\nPATH\nTS\nNONCE\nsha256(body)`. Nonces are single-use (Redis). See `huf.ai.runtime.runners.client_headers`.
- Capabilities: `max_concurrency`, `tiers`, `providers`, `gpu`, `browser`, `docker`, `ssh`. Pool-required
  capabilities the runner lacks produce a warning on the Runner and in `register`/`describe`.
- Heartbeat writes the DB at most every 30 s; the `mark_offline_runners` cron (every minute) sets
  Online runners silent for `huf_runner_offline_s` (default 120) to Offline.
- Rate limit: `huf_runner_rate_limit_per_min` (default 240) per token.
