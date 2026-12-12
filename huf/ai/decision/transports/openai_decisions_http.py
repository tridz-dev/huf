"""HTTP transport for the OpenAI ``/v1/decisions`` wire (input + questions).

Also the generic "OpenAI-compatible with decisions" path: any endpoint that speaks this wire
is a deployment with ``wire_protocol=openai_decisions`` plus a base URL, endpoint path and
model id, and optional ``transport_config_json`` (auth header/scheme, extra headers,
``model_field``). No vendor logic lives here.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from huf.ai.decision.transports.base import TransportInfo
from huf.ai.decision.transports.http_base import HttpTransportBase
from huf.ai.decision.transports.openai_translate import openai_to_systemone, systemone_to_openai

_DEFAULT_ENDPOINT_PATH = "/v1/decisions"


class OpenAIDecisionsTransport(HttpTransportBase):
	info = TransportInfo(
		id="openai_decisions",
		label="OpenAI Decisions (/v1/decisions)",
		default_endpoint_path=_DEFAULT_ENDPOINT_PATH,
		available=True,
		unavailable_reason=None,
		config_fields=[
			{"fieldname": "base_url", "label": "Base URL", "fieldtype": "Data", "required": True, "secret": False},
			{"fieldname": "api_key", "label": "API key", "fieldtype": "Password", "required": True, "secret": True},
			{"fieldname": "endpoint_path", "label": "Endpoint path", "fieldtype": "Data", "required": False, "secret": False},
		],
	)
	default_endpoint_path = _DEFAULT_ENDPOINT_PATH

	def encode(self, payload: Mapping[str, Any]) -> Mapping[str, Any]:
		body = systemone_to_openai(payload)
		field = self.settings.config.get("model_field", "model")
		if field != "model":
			body[field] = body.pop("model")
		return body

	def decode(self, status: int, body: Mapping[str, Any], payload: Mapping[str, Any]) -> Mapping[str, Any]:
		return openai_to_systemone(body, payload)
