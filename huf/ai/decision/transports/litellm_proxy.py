"""LiteLLM proxy transports. Thin subclasses of the two HTTP transports: no ``litellm`` import.

A LiteLLM proxy (>= 1.104.3 for System One) is just an HTTP endpoint with a virtual key sent
as ``Authorization: Bearer``. ``transport_config_json.litellm_model`` selects the proxy's
``model_name`` alias when it differs from the deployment's provider model id.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from huf.ai.decision.transports.base import TransportInfo
from huf.ai.decision.transports.openai_decisions_http import OpenAIDecisionsTransport
from huf.ai.decision.transports.systemone_http import SystemOneTransport


def _info(base: TransportInfo, transport_id: str, label: str) -> TransportInfo:
	return TransportInfo(transport_id, label, base.default_endpoint_path, True, None, base.config_fields)


class _AliasMixin:
	def _with_alias(self, payload: Mapping[str, Any]) -> Mapping[str, Any]:
		alias = self.settings.config.get("litellm_model")
		return {**payload, "model": alias} if alias else payload


class LiteLLMProxySystemOneTransport(_AliasMixin, SystemOneTransport):
	info = _info(SystemOneTransport.info, "litellm_proxy_systemone", "LiteLLM proxy (System One)")

	def encode(self, payload):
		return super().encode(self._with_alias(payload))


class LiteLLMProxyDecisionsTransport(_AliasMixin, OpenAIDecisionsTransport):
	info = _info(OpenAIDecisionsTransport.info, "litellm_proxy_decisions", "LiteLLM proxy (OpenAI Decisions)")

	def encode(self, payload):
		return super().encode(self._with_alias(payload))
