"""HTTP transport for the ``systemone`` wire protocol (``/v1/systemone``).

Serves OpenCode Zen / Jev System One and any provider speaking the same wire. The payload is
already canonical System One, so no translation happens here; shared HTTP machinery lives in
``http_base``.
"""

from __future__ import annotations

from huf.ai.decision.transports.base import TransportInfo
from huf.ai.decision.transports.http_base import (
	HttpTransportBase,
	_backoff_delay,
	_decode_body,
	_remaining_time,
	_resolve_max_retries,
	_resolve_timeout,
)

_DEFAULT_ENDPOINT_PATH = "/v1/systemone"

_CONFIG_FIELDS = [
	{"fieldname": "base_url", "label": "Base URL", "fieldtype": "Data", "required": True, "secret": False},
	{"fieldname": "api_key", "label": "API key", "fieldtype": "Password", "required": True, "secret": True},
	{"fieldname": "endpoint_path", "label": "Endpoint path", "fieldtype": "Data", "required": False, "secret": False},
]


class SystemOneTransport(HttpTransportBase):
	info = TransportInfo(
		id="systemone",
		label="System One (/v1/systemone)",
		default_endpoint_path=_DEFAULT_ENDPOINT_PATH,
		available=True,
		unavailable_reason=None,
		config_fields=_CONFIG_FIELDS,
	)
	default_endpoint_path = _DEFAULT_ENDPOINT_PATH


def build_transport(deployment_doc, *, timeout: float, deadline: float | None = None, opener=None):
	"""Build a systemone-wire transport callable for one Decision Deployment."""
	return SystemOneTransport.from_deployment(deployment_doc, timeout=timeout, deadline=deadline, opener=opener)


def _resolve_url(provider_doc, deployment_doc) -> str:
	from huf.ai.decision.transports.http_base import _resolve_url as resolve

	return resolve(provider_doc, deployment_doc, _DEFAULT_ENDPOINT_PATH)
