# Decision transports

A transport is the wire: it moves bytes to a decision provider and back. It is
separate from the backend, which is the semantic adapter (see
[decision-backends.md](decision-backends.md)).

## Contract

Defined in `huf/ai/decision/transports/base.py` (contract section 2.1):

```python
class TransportError(Exception):   # .status, .code, .retryable
    ...

@dataclass(frozen=True)
class TransportInfo:
    id: str
    label: str
    default_endpoint_path: str     # "/v1/systemone", "/v1/decisions", or "" for an SDK
    available: bool                # False when an optional dependency is missing
    unavailable_reason: str | None
    config_fields: list[dict]      # {"fieldname","label","fieldtype","required","secret"}

class DecisionTransport(Protocol):
    info: ClassVar[TransportInfo]

    @classmethod
    def from_deployment(cls, deployment_doc, *, timeout: float, deadline: float | None): ...

    def __call__(self, payload: Mapping[str, Any]) -> tuple[int, Mapping[str, Any]]: ...

    def healthcheck(self) -> tuple[bool, str]: ...
```

`__call__` takes and returns the **System One canonical payload**. Every
transport accepts the JSON that `backends/jev.py` builds and returns the same
shape. A transport that talks another wire format translates inside itself.
Backends never see a foreign format.

## Live wire check (OpenCode Zen, jev-1.13-free)

Checked against the real service on 2026-12-09. A choice answer comes back as
`{"type": "choice", "choice": ..., "confidence": 1, "probabilities": {...}}` and a judge
answer as `{"type": "noul", "noul": 0.95}` (no confidence or probabilities). `usage` carries
`input_tokens`, `output_tokens` and `cost` (0 on the free tier), plus a provider-specific
`opencode` block that Huf ignores. Because choice answers carry probabilities and confidence,
the Jev family and deployment must declare both capabilities; the runtime rejects an answer
that carries a field its deployment does not declare. Box questions were not exercised.

`usage.cost`, when the provider sends a finite non-negative number (0 included), is stored on
the Decision Call as `cost` with `cost_source = provider_reported`; without it both stay empty.

## Provider errors

`post_json` returns `(status, {"error_summary": "HTTP 400: <provider message>"})` for a 4xx
and for a 5xx that stays after retries. The message is the provider's own text, cut to 200
characters, with anything that looks like a key or token masked; headers are never included.
The backend copies it to `DecisionResponse.error_detail`, and the REST API returns it as
`error.details.provider_error` next to `error.details.decision_call` (the Decision Call to open)
for `deployment_unavailable` and `decision_failed` responses. A custom transport can do the same
by returning `{"error_summary": ...}` as the body of a non-2xx result.

## Built-in transports

| Id | Module | Notes |
|---|---|---|
| `systemone` | `systemone_http.py` | Canonical format on the wire. |
| `openai_decisions` | `openai_decisions_http.py` | Translates System One to and from `/v1/decisions` (question types `predicate`, `choice`, `score`; `box` is passed through but is not in OpenAI's documentation). |
| `openai_chat_json` | reserved | Not implemented. |
| `litellm_proxy` | `litellm_proxy.py` | A subclass of the HTTP transports that sets LiteLLM's `api_base` and auth headers. |
| `litellm_sdk` | `litellm_sdk.py` | Optional. `available=False` when `litellm` is older than 1.104.3 or missing. |

## Registering a transport from an installed app

```python
# your_app/hooks.py
huf_decision_transports = {
    "acme_wire": "your_app.transports.acme.AcmeTransport",
}
```

Rules:

- Built-in ids cannot be overridden. A third-party id that collides with a
  built-in is ignored and the built-in stays.
- A broken entry (import error, missing class) does not break the registry.
  `list_transports()` returns it with `available=False` and a reason.
- `get_transport_class(id)` raises `ValueError` for an unknown or unavailable
  id. Deployments store the id in `wire_protocol`, which is validated against
  the registry.

## Minimal transport

```python
from dataclasses import dataclass
from typing import ClassVar, Mapping, Any

from huf.ai.decision.transports.base import TransportInfo


@dataclass
class AcmeTransport:
    base_url: str
    api_key: str
    timeout: float

    info: ClassVar[TransportInfo] = TransportInfo(
        id="acme_wire",
        label="Acme wire",
        default_endpoint_path="/v1/systemone",
        available=True,
        unavailable_reason=None,
        config_fields=[
            {"fieldname": "api_key", "label": "API key", "fieldtype": "Password",
             "required": True, "secret": True},
        ],
    )

    @classmethod
    def from_deployment(cls, deployment_doc, *, timeout, deadline=None):
        # Read the key from the AI Provider password field, never from a plain field.
        return cls(base_url=deployment_doc.base_url_override, api_key=_read_key(deployment_doc),
                   timeout=timeout)

    def __call__(self, payload: Mapping[str, Any]):
        # POST payload to base_url + endpoint; return (status, json_body).
        # Raise TransportError with retryable=True for 429 and 5xx.
        ...

    def healthcheck(self):
        return True, "ok"
```

`_read_key` is app code. It reads the secret from the linked AI Provider. Keys
never go into `transport_config_json`, responses, logs or traces.

## Checked wire facts

Checked against vendor documentation on 2026-12-05:

- OpenAI `/v1/decisions`: request `model`, `input`, `questions[]` with `type`, `name`,
  `instructions`; `choices` are `{value, description}`; `levels` are `{label, description}`.
  Answers echo `type` and `name` and carry `probability` (predicate), `choice`,
  `score`, `probabilities` (a list) and `confidence`; `usage.input_tokens` is documented.
- System One (TypeSafe, Laya, Cloudflare Clef, Perplexity): `model`, `state`, a `questions`
  map keyed by name; answers keyed by name with `noul`, `choice`, `score`, `probabilities`
  (a map), `confidence`; `usage.input_tokens` and `output_tokens`.
- Paths: TypeSafe, Laya and LiteLLM use `/v1/systemone`; Perplexity's own API takes the
  System One body at `/v1/decisions`; Cloudflare's direct path is
  `/client/v4/accounts/{account_id}/ai/run/@cf/cloudflare/clef`.
- `box` is documented for TypeSafe only (images header required); Clef, Perplexity (which has
  `locate` instead) and Laya do not document it.

## Optional dependencies

Put an optional library import inside `from_deployment` or inside a
`discover` step, and set `available=False` with a reason when it is missing.
Huf must still import and run without it. The `litellm_sdk` transport is the
reference: the core package never imports `litellm` outside that module.

## Testing

- Unit test `__call__` against a canned `(status, body)`.
- Test `TransportError` for 429 and 5xx (`retryable=True`) and for 4xx
  (`retryable=False`).
- Check the registry lists your transport with `available=True` and that a
  built-in id cannot be overridden.

## Unverified

- The `openai_chat_json` id is reserved in the contract. Nothing implements it
  yet.
- The exact `deployment_doc` field names (`base_url_override`,
  `transport_config_json`) are contract fields. Confirm they exist in the
  merged doctype before relying on them.
- `box` over `/v1/decisions` and `usage.output_tokens` on the OpenAI wire were not found in OpenAI's page.
