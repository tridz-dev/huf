# Production hardening for self-hosters

> Self-assessed by the maintainers, dated 2026-12-26, against commit `5cebb825a6`. This is not a certification, audit or attestation by OWASP or any third party.

Concrete settings for running Huf in production. Keys marked *site config* are set with
`bench --site <site> set-config <key> <value>`. Each Huf-specific key cites where the code reads it.

## 1. Network and TLS

- Terminate TLS at nginx (`bench setup nginx`, then Let's Encrypt via `bench setup lets-encrypt <site>`).
  Huf does not terminate TLS itself.
- Add at the proxy: `Strict-Transport-Security: max-age=31536000; includeSubDomains`,
  `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, and a
  Content-Security-Policy that allows only your own origin plus any embed hosts you use.
- Hide server versions (`server_tokens off;`).
- Block egress from app servers to internal networks (cloud metadata `169.254.169.254`, RFC 1918
  ranges) at the firewall too. Huf's SSRF guard (`huf/ai/outbound/ssrf.py:140`) is a second layer,
  and is bypassed if you set an `HTTP(S)_PROXY` in the worker environment (see
  [architecture doc](../architecture/security.md)).
- Expose only 80/443. Keep Redis, MariaDB and socketio on private interfaces.

## 2. Frappe settings

| Setting | Value | Where |
|---|---|---|
| `developer_mode` | `0` | site config; also gates `huf/www/huf.py:242` |
| `ignore_csrf` | unset | site config; disabling it removes CSRF (`huf/api/v1/router.py:99`) |
| `allow_cors` | your exact origins, never `*` | site config |
| Two-factor authentication | on for System Manager and Huf admin roles | System Settings |
| Password policy | enable strength check, minimum score 3 | System Settings |
| Session expiry | `08:00` or shorter | System Settings |
| Login attempts / lockout | enabled | System Settings |
| `encryption_key` | back it up separately; without it encrypted Password fields (provider keys) are lost | `site_config.json` |

## 3. Huf switches

| Key (site config) | Recommended | Effect / evidence |
|---|---|---|
| `huf_ai_disabled` | `0`; set `1` as the emergency stop | Switches all AI runs off, read fresh each call: `huf/ai/run_budget.py:27-43` |
| `huf_python_execution_enabled` | `0` unless you need code nodes | Kill switch for Python execution, default off: `huf/ai/flow/code_node.py:74` |
| `huf_enforce_isolation_tier` | `1` | Enforce Execution Profile isolation tiers: `huf/ai/runtime/isolation.py:131-137` |
| `huf_ssh_allow_unrestricted_network` | `0` | Do not allow SSH tools unrestricted network: `huf/patches/v1/allow_unrestricted_ssh_network_for_existing.py:11` |
| `huf_runner_api_enabled` | `0` unless you use remote runners | Turns the guest runner API on: `huf/ai/runtime/runners.py:46` |
| `huf_ai_memory_retention_days` | e.g. `180` | Purges old memory: `huf/ai/memory/purge.py:1-5` |
| Agent Settings `max_depth` | `3`–`5` | Delegation depth limit: `huf/ai/run_budget.py:117-123` |

## 4. Agents, tools and guests

- Leave `allow_guest` off on agents unless the agent is meant to be public. Public agents should have
  read-only tools only.
- Do not mark HTTP tools `allowed_for_guest`; if you must, always set `base_url` (see F-1 in
  [`threat-model.md`](threat-model.md#findings)).
- Turn on confirmation for every tool with write or external side effects.
- Use Execution Profiles with `Scratch Only` or `None` filesystem policy and an explicit Network
  Access Policy. For untrusted code prefer the docker runtime provider over the in-process sandbox,
  which has no OS network namespace (F-3).
- Register only MCP servers you run or trust. Review their tool lists after each upgrade.

## 5. Provider keys

- Use one AI Provider record per provider account; give each a key with a provider-side spend cap.
- Rotate keys at least yearly and after staff changes; Huf has no automatic rotation.
- Run web workers with one thread per process (`gunicorn --threads 1`) if you use providers on the
  LiteLLM env-var path, to avoid F-2.
- Prefer local providers (Ollama, LM Studio) for data that must not leave your network.

## 6. Gateways

- Set every gateway's webhook secret / app secret / verify token; unsigned webhooks are refused.
- Use a separate WhatsApp/Telegram/Slack app per environment (staging vs production).

## 7. Logging and monitoring

- Enable `Track Changes` on AI Provider, Agent and Agent Tool Function (Customize Form) until it ships
  by default (F-4).
- Ship Frappe Error Log and nginx logs to central storage; alert on spikes of 403/429 on
  `/api/method/huf.*` webhook paths.
- Review Agent Run and Agent Tool Call records for unexpected tools or hosts.

## 8. Updates and supply chain

- Track Huf releases and Frappe security releases; update at least monthly.
- Before upgrading, run `pip-audit` in the bench env and `yarn npm audit` in `apps/huf/frontend`.
- Keep daily encrypted backups (`bench --site <site> backup --with-files`) off-host, and test restores.
