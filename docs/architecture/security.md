# Security: SSRF Protection and API Key Management

Outbound HTTP uses the SSRF helpers in `huf/ai/outbound/ssrf.py`, exposed through
`huf/ai/http_handler.py`. Coverage varies by caller: some paths connect to the resolved,
validated addresses; others use `validate_url()` as a check and then make a separate request.
Provider credentials are stored using Frappe's encrypted `Password` field type.

## SSRF Protection

### Resolution and connection pinning

`resolve_public_ips(url)` in `huf/ai/outbound/ssrf.py` accepts only HTTP(S), resolves all A/AAAA
answers, and rejects the URL if any answer is not public. `validate_url(url)` wraps this check for
callers that only need a yes/no result. A caller that will make the request should retain the
resolved addresses and use `_send(method, url, ips, ...)`: the pinned adapter connects to those
addresses while preserving the hostname for the HTTP Host header and TLS verification. This
prevents a changed DNS answer between validation and connection on the direct connection path.
When an environment HTTP proxy is configured, the proxy resolves the hostname itself and address
pinning does not apply.

### HTTP tool path

`huf.ai.http_handler.handle_http_request` is the whitelisted HTTP tool entry point. It resolves and
pins the destination, manually follows redirects after resolving and pinning each next hop, limits
methods, response size, and timeout, and checks the `agent.use` capability for authenticated users.
The built-in `http_request` tool delegates to this path; its Guest handling is also explicit in
`huf.ai.http_handler.http_request`. Flow calls this same tool through
`huf/ai/flow/tool_executor.py` and the shared tool invocation path, so the current Flow `tool.call`
path does not have the old raw `requests.request` bypass described in the earlier draft.

Guest calls are limited further: a tool marked `allowed_for_guest` must have a `base_url`, and a
Guest request (including every redirect hop) must stay on that URL's origin; otherwise it is refused
with status 403. Every URL still goes through `resolve_public_ips`. The whitelisted endpoints are
rate limited per caller and tool (the session user, or the request IP for Guest) through
`huf.rate_limit_compat.compat_rate_limit`; on Frappe v15, which lacks user keying, the counter
falls back to IP plus tool name. Logged-in users with `agent.use` are not affected by the Guest rules.

### Call sites and limits

| Call site | Current behavior |
|---|---|
| Agent HTTP tools and Flow `tool.call` with `http_request` | Use the HTTP handler's resolved-address connection and guarded redirects. |
| Sandboxed `http.request` (`huf/ai/tools/execution/broker.py`) | Applies the Execution Profile network policy, then delegates to the HTTP handler. |
| Media image fetch (`huf/ai/handlers/media.py`) | Uses `_http_request`, which resolves and connects to the validated addresses. |
| Knowledge URL ingestion (`huf/ai/knowledge/extractors/url.py`) | `fetch_pinned` resolves and checks each hop with `resolve_public_ips`, connects through `_send` to those addresses, and follows redirects manually (max 5), checking every `Location` the same way. The preview endpoint's `validate_url` call is an early check; the fetch itself goes through the extractor. |
| MCP connection setup (`huf/ai/mcp_connection_resolver.py`) | Calls `validate_url` when checking server/resource URLs. Review the actual MCP transport separately before assuming connection pinning or redirect behavior. |

Do not treat `validate_url()` alone as a guarantee that the later connection goes to the checked
address. For new network paths, use the resolved IPs with `_send` or the guarded HTTP handler,
and verify how redirects and configured proxies behave.

## API Key Management

### Storage: `AI Provider` doctype

`huf/huf/doctype/ai_provider/ai_provider.json` stores the `api_key` field as Frappe's `Password` fieldtype, which Frappe encrypts at rest and never returns via normal `get_doc`/API reads — it must be explicitly unlocked with `.get_password("api_key")` server-side. `AIProvider.validate()` (`huf/huf/doctype/ai_provider/ai_provider.py:9-11`) enforces that cloud providers must have a key (`validate_api_key`, `huf/huf/doctype/ai_provider/ai_provider.py:29-36`), while local LLM providers (Ollama, LM Studio) are allowed to skip it and get a dummy `"not-needed"` placeholder for legacy callers that expect a truthy value.

`get_configured_providers()` (`huf/huf/doctype/ai_provider/ai_provider.py:59`) is the whitelisted method the frontend uses to check which providers are usable — it calls `.get_password("api_key")` server-side to check for presence but only returns provider `name`/`provider_brand`, never the key itself.

The `MCP Server` doctype follows the same pattern for its own secrets: `auth_header_value`, `oauth_client_secret`, `oauth_access_token`, and `oauth_refresh_token` are all `Password` fields (`huf/huf/doctype/mcp_server/mcp_server.json`), unlocked via `.get_password(...)` only when building request headers (`huf/ai/mcp_client.py:379`).

### How keys reach the provider SDK/API call

Each provider integration pulls the key at call time with `frappe.get_doc("AI Provider", provider).get_password("api_key")` — see `huf/ai/providers/anthropic.py:59`, `huf/ai/providers/google.py:59`, `huf/ai/providers/openrouter.py:40`, and `huf/ai/providers/litellm.py:527,1127,1179,1272`. There is no separate secrets vault or in-memory cache layer; the DB is the source of truth on every call.

**Where the old AGENTS.md undersold the mechanism**: the "Environment Variables" bullet described this as something specific to OpenRouter. In the current LiteLLM integration, `_setup_api_key()` (`huf/ai/providers/litellm.py:417-449`) is the general mechanism for *all* LiteLLM-routed providers, not just OpenRouter:

- A fixed map of known providers (OpenRouter, xAI/Grok, DeepSeek, Mistral, DashScope, Google/Gemini, Cohere, Perplexity, Moonshot) writes the key into a provider-specific `os.environ[...]` variable (`huf/ai/providers/litellm.py:424-438`), because LiteLLM's SDK for those providers reads credentials from the environment rather than accepting them as a call parameter.
- Other providers get the key passed directly as `completion_kwargs["api_key"]` (`huf/ai/providers/litellm.py:442`), which is the safer of the two mechanisms since it doesn't touch process-global state.
- For genuinely unknown providers, HUF *also* sets a heuristic `<PROVIDER>_API_KEY` env var as a fallback (`huf/ai/providers/litellm.py:444-449`), on top of the `api_key` kwarg.

This means: **for the providers in the env-var map, the API key is written into the process's environment variables on every request**, not scoped to that request or that thread. In a multi-worker/multi-threaded Frappe process handling concurrent requests for different `AI Provider` records of the same brand (e.g. two different OpenRouter accounts), this is a potential cross-request key confusion / leak surface — the code does not scope or lock around this write. This is a real property of the current implementation worth knowing about; it is not called out anywhere in the old AGENTS.md.

### Isolation and access control

- Each `AI Provider` record's key is independent — there's no shared secret store, so compromising one provider record doesn't expose others.
- Reading a provider's key requires Frappe-level read permission on the `AI Provider` doctype plus calling `.get_password()`, which itself is gated by Frappe core (raises `frappe.PermissionError` for users without the right to view the encrypted value). HUF does not add extra access-control logic on top of this — it relies entirely on standard Frappe DocType permissions.
- There is no key rotation or expiry mechanism specific to `AI Provider`. `AI Provider`, `Agent` and
  `Agent Tool Function` have `track_changes` enabled, so edits are recorded as Version documents.
  Secret fields (`AI Provider.api_key`, `Agent Tool HTTP Header.value`) are `Password` fields, whose
  document value is a mask, so Version diffs do not contain the secret.

## See also

- `docs/reference/doctypes.generated.md` for the full `AI Provider` (and `MCP Server`) field schema.
