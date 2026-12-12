# Decision backends

A decision backend is the semantic adapter: it turns one Huf decision request
(state plus questions) into a call to a decision engine and maps the answer
back. Backends never choose a wire format. They receive and return the System
One canonical payload through a transport (see
[decision-transports.md](decision-transports.md)).

## What a backend must provide

The protocol is `huf.ai.decision.backends.base.DecisionBackend`:

| Member | Kind | Purpose |
|---|---|---|
| `adapter_id()` | classmethod, required | Stable id, for example `"jev_system_one"`. Stored on Decision Model Family. |
| `capabilities()` | method, required | Returns `DecisionCapabilities` (primitives, parallel questions, probabilities, confidence, input modalities). |
| `evaluate(request)` | method, required | Takes one `DecisionBackendRequest`, returns one `DecisionResponse`. Never raise for a provider failure: return a response with a failure `DecisionStatus`. |
| `healthcheck()` | method, required by the protocol | Returns `bool`. Huf does not call it today: the setup wizard test sends one real judge question through `evaluate`. Implement it anyway (delegate to the transport's `healthcheck()`). |
| `from_deployment(spec, transport)` | classmethod, optional | Builds the backend from a `DeploymentSpec` (identity, effective capabilities, wire protocol) and the built transport. Without it, Huf calls the zero-argument constructor, which then has no transport. A real backend defines it. |

Optional members may be added later. Do not rely on any member outside this
list.

Rules that Huf enforces around every backend:

- The runtime owns policy validation, state minimisation, capability checks,
  gating, fallback, telemetry and redaction. A backend does none of these.
- Only the bound state reaches the backend. Do not read agent context or
  conversation history from anywhere.
- Text-only engines must reject non-text modalities with an error. Do not
  stringify audio, images or binary data.
- Return normalised answers and usage. Never return raw credentials, and never
  log the request body at info level.

Huf checks only that the loaded object has callable `evaluate` and
`capabilities`. A class that is missing either is refused with
`BACKEND_NOT_REGISTERED`.

## Registering a backend from an installed app

Declare the adapter in your app's `hooks.py`:

```python
huf_decision_backends = {
	"acme_judge": "acme_decision.backends.acme.AcmeJudgeBackend",
}
```

Huf reads the `huf_decision_backends` hook from every installed app, in the
order Frappe lists the apps. A duplicate id is ignored and the first
registration stays. The adapter id `fake` can never be replaced. Huf's own ids
(`jev_system_one`, `system_one`, `structured_llm`, `local_rules`, `classifier`,
`similarity`) are registered through Huf's own hooks, so they are protected only
because Huf is listed before apps that depend on it. Choose your own id and do
not reuse one of these.

The runtime stores only the adapter id on a Decision Model Family. It never
stores an import path, so a database row cannot point Huf at arbitrary code.

Frappe caches hooks. After you install or change an app, clear the cache and
restart the bench, or the new adapter and catalog entries do not show up.

## Worked example: Acme Judge

The folder `docs/extending/examples/decision_backend_demo/` holds a complete
sample app, `acme_decision`. It is pure Python and needs no install: its tests
put the folder on `PYTHONPATH` and patch `frappe.get_hooks` the way an installed
app would answer. Huf needs no change.

```
decision_backend_demo/
  README.md
  acme_decision/
    hooks.py              # the two hooks
    backends/acme.py      # the DecisionBackend
    catalog.py            # catalog entries (plain dicts)
```

`acme_decision/hooks.py`:

```python
app_name = "acme_decision"

huf_decision_backends = {
	"acme_judge": "acme_decision.backends.acme.AcmeJudgeBackend",
}

huf_decision_catalog = [
	"acme_decision.catalog.entries",
	"acme_decision.catalog.catalog_only_entries",
]
```

`huf_decision_catalog` is a list of dotted paths. Each path names a function
that returns a list of catalog entry dicts.

`acme_decision/backends/acme.py` (shortened; the full file is in the demo):

```python
@dataclass
class AcmeJudgeBackend:
	transport: Any
	identity: DecisionIdentity
	_capabilities: DecisionCapabilities = _CAPABILITIES

	@classmethod
	def adapter_id(cls) -> str:
		return "acme_judge"

	@classmethod
	def from_deployment(cls, spec, transport):
		return cls(transport=transport, identity=spec.identity, _capabilities=spec.effective_capabilities)

	def capabilities(self) -> DecisionCapabilities:
		return self._capabilities

	def healthcheck(self) -> bool:
		ok, _reason = self.transport.healthcheck()
		return ok

	def evaluate(self, request: DecisionBackendRequest) -> DecisionResponse:
		payload = _to_system_one(request, self.identity)
		status, body = self.transport(payload)   # a failure maps to a DecisionStatus
		return _from_system_one(status, body, request, self.identity, self.adapter_id())
```

Facts to rely on:

- `request.policy.questions` holds the questions; each has `id`, `kind`,
  `instructions` and `options` (each option has `id` and `description`).
  `request.state` is the already-minimised state.
- The transport takes and returns the System One canonical payload (see
  `huf/ai/decision/backends/jev.py`). Judge becomes `{"type": "noul"}`, select
  becomes `{"type": "choice", "criteria": {...}}`, and the answer comes back as
  `answers[question_id]["noul"]` or `["choice"]`.
- Use `spec.identity` and `spec.effective_capabilities` from `from_deployment`.
  The effective capabilities are the family defaults narrowed by the
  deployment flags the user set in the wizard.
- A question kind your engine does not support must not reach `evaluate`:
  leave it out of `capabilities().primitives` and the runtime refuses the
  policy before any call is made.
- Map transport errors to a `DecisionStatus` (`TimeoutError` to `TIMEOUT`,
  `PermissionError` to `AUTHENTICATION_FAILED`, HTTP 429 to `RATE_LIMITED`,
  5xx to `UNAVAILABLE`, a body you cannot read to `INVALID_RESPONSE`).

`acme_decision/catalog.py` (the hook returns plain dicts, one per entry):

```python
def entries():
	return [
		{
			"key": "acme/acme-judge",
			"label": "Acme Judge",
			"vendor": "Acme",
			"family": "Acme Judge",
			"adapter_id": "acme_judge",
			"wire_protocol": "systemone",
			"default_base_url": None,
			"endpoint_path": "/v1/systemone",
			"provider_model_id": "acme-judge-1",
			"capabilities": {
				"supports_select": True,
				"supports_judge": True,
				"supports_score": False,
				"supports_parallel_questions": True,
				"supports_probabilities": False,
				"supports_confidence": False,
			},
			"pricing": None,
			"docs_url": None,
			"needs": ["api_key", "base_url"],
			"verification": "unverified",
		}
	]
```

Entry rules, checked when the catalog loads:

- `key` is `vendor/model`, matching `^[a-z0-9_.-]+/[A-Za-z0-9_.:-]+$`. A key that
  already exists (built-in entries come first) is ignored.
- `label`, `vendor`, `family`, `adapter_id`, `wire_protocol` and
  `provider_model_id` are required strings. `wire_protocol` must not be empty.
- `needs` may contain only `api_key`, `base_url` and `model_id`.
- `capabilities` values must be booleans; a missing flag counts as false.
- `endpoint_path` must start with `/` (except for the `litellm_sdk` wire).
- Unknown fields, including a `source` field, are ignored. Huf sets `source` to
  `hook` itself.
- An invalid entry is skipped and an Error Log row titled "Decision catalog
  entry skipped" is written. It never breaks the wizard.
- `verification` is `verified`, `documented` or `unverified`. Use `unverified`
  unless you have run the model.

Install the app on a site and the entry appears in the setup wizard. The user
adds an API key and a base URL there. No key is ever stored in the app. The
wizard puts a model with an adapter Huf does not know under the generic
"Structured Llm" class; that only affects grouping, not behaviour.

To check an app before you ship it, call
`huf.ai.decision.catalog.lint.lint_catalog()`. It returns a list of errors:
unregistered adapter, unregistered wire protocol, a path without a leading `/`,
a duplicate key, and any Bedrock entry. An empty list is clean.

## Entries without code

A model that already speaks System One or OpenAI Decisions needs no backend.
Point a catalog entry at the existing adapter (`jev_system_one`) and wire
(`systemone` or `openai_decisions`). The demo's `catalog_only_entries()` does
this for a Clef-like and a GPT-6 Luna-like model. The user steps are in
[Add a model without code](../user/decisions/add-model-without-code.md).

## Testing a backend

- Unit test `evaluate` with a fake transport, a callable that returns a fixed
  `(status, body)` tuple. Do not call the network.
- Check `capabilities()` matches what the engine really does. A wrong flag
  makes policies fail capability checks, which is the intended guard.
- Load the backend through `huf.ai.decision.registry.resolve_backend` rather
  than importing the class, so the hook path is tested too, then run it with
  `DecisionRuntime().evaluate(request, backend)`.
- The demo's tests, `huf/ai/decision/tests/test_third_party_demo.py`, show the
  whole path: registry discovery, catalog listing and lint, the setup wizard
  (`setup_deployment`) creating the model and deployment, and a decision through
  the loaded deployment chain with the HTTP layer replaced by a fake. They
  simulate an installed app by patching `frappe.get_installed_apps` and
  `frappe.get_hooks`. Run them with:

  ```
  bench --site <site> run-tests --module huf.ai.decision.tests.test_third_party_demo
  ```

## Unverified

- `docs_url`, `pricing` and the `verification` values on a hook entry are shown
  in the wizard but not checked by Huf.
- The demo has been run against a fake HTTP layer only, never a live Acme
  service (there is none).
