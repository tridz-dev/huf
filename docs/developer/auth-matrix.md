# Developer API auth matrix

Which credential each client uses against the v1 developer API
(`/huf/api/v1/*`), and how a client discovers what the server supports.

## Credentials

| Client | Credential | Header / source | Notes |
| --- | --- | --- | --- |
| Scripts, SDK, CLI | Huf API key | `X-Huf-Api-Key` (SDK reads `HUF_API_KEY`) | Scope-checked per route (`x-huf-scope`). |
| Device login (CLI, desktop) | Device-login key | Minted by `/auth/device/*` for the approving user | Key is minted as the approving user. |
| Browser / OAuth clients | OAuth token | `Authorization: Bearer` | Reserved `AuthMode.OAUTH` resolver. |
| Desktop / Runner (external runner) | Huf API key, same as SDK | `HUF_API_KEY` env, `X-Huf-Api-Key` header | Bespoke device secrets are not removed; existing flows keep working. |
| Frappe desk session | Session cookie | Ambient session | Only for the desk UI, not for external clients. |

## Capability handshake

Clients call `GET /huf/api/v1/me` (no scope required) after authenticating.
The response includes the resolved principal plus handshake fields:

- `api_version`: contract version the server speaks, currently `"v1"`.
- `features`: sorted list of supported auth/handshake flags. Currently
  `api_key`, `capabilities`, `device_login`, `oauth`.
- `auth_type`: how this request was authenticated (`session`, `api_key`, `oauth`).
- `capabilities`: Huf permission capabilities for the principal.

Compatibility rules:

- Flags are additive. A client must ignore unknown flags.
- Removing or renaming a flag, or changing `api_version`, is a breaking change
  and requires a new API version (see the API v1 versioning policy).
- A client that does not find a feature it needs should fall back to the
  device-secret flow it already uses rather than failing hard.

## Runner status

The external runner (`scripts/external_runner/runner.py`, from #869) is not
present on this branch. Its `HUF_API_KEY` handling and `/me` handshake are to be
wired when #869 lands; until then this document is the contract it must follow.
