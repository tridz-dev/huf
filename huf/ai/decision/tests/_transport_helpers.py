"""Shared fakes for transport tests: provider/deployment docs and an HTTP opener (no network)."""

from __future__ import annotations

import io
import json
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

SECRET = "sk-test-secret-value"


def provider(*, name="Prov", brand="custom", api_base_url="https://api.example.com", is_local_llm=False, api_key=SECRET, timeout_seconds=30):
	return SimpleNamespace(
		name=name, provider_brand=brand, api_base_url=api_base_url, is_local_llm=is_local_llm,
		timeout_seconds=timeout_seconds, get_password=lambda field, raise_exception=False: api_key,
	)


def deployment(**overrides):
	values = dict(
		provider="Prov", provider_model_id="m-1", wire_protocol="systemone", endpoint_path=None,
		latency_budget_ms=None, provider_metadata_json=None, transport_config_json=None, base_url_override=None,
	)
	values.update(overrides)
	return SimpleNamespace(**values)


class Response:
	def __init__(self, status, body):
		self.status, self._body = status, body

	def read(self):
		return json.dumps(self._body).encode("utf-8")

	def __enter__(self):
		return self

	def __exit__(self, *args):
		return False


class FakeOpener:
	"""Records requests and replays queued responses (a ``(status, body)`` tuple, or an exception)."""

	def __init__(self, *responses):
		self.responses = list(responses)
		self.requests = []

	def __call__(self, request, timeout):
		self.requests.append(request)
		item = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
		if isinstance(item, BaseException):
			raise item
		status, body = item
		if status >= 400:
			raise HTTPError(request.full_url, status, "err", {}, io.BytesIO(json.dumps(body).encode("utf-8")))
		return Response(status, body)

	@property
	def last_body(self):
		return json.loads(self.requests[-1].data.decode("utf-8"))

	@property
	def last_headers(self):
		return {k.lower(): v for k, v in self.requests[-1].header_items()}


def patched_provider(prov):
	return patch("frappe.get_doc", return_value=prov)


SYSTEMONE_PAYLOAD = {
	"model": "m-1",
	"state": "Order is late and damaged.",
	"questions": {
		"urgent": {"type": "noul", "instructions": "Urgent?"},
		"dept": {"type": "choice", "instructions": "Team?", "criteria": {"returns": "Refunds", "shipping": "Delays"}},
		"anger": {"type": "score", "instructions": "How angry?", "criteria": ["Calm", "Angry"]},
	},
}

OPENAI_RESPONSE = {
	"answers": [
		{"name": "urgent", "type": "predicate", "probability": 0.9},
		{"name": "dept", "type": "choice", "choice": "shipping", "probabilities": [{"value": "shipping", "probability": 0.8}, {"value": "returns", "probability": 0.2}]},
		{"name": "anger", "type": "score", "score": 1, "confidence": 0.7},
	],
	"usage": {"input_tokens": 12, "output_tokens": 3},
}
