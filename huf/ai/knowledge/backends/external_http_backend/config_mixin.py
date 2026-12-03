"""Config schema and validation for the external HTTP backend."""

import json
from typing import Any
from urllib.parse import urlparse

from huf.ai.knowledge.filters import (
	OPERATORS,
)

from .helpers import (
	AUTH_TYPES,
	DEFAULT_MAX_RESPONSE_BYTES,
	DEFAULT_TIMEOUT_MS,
	IDENTITY_FIELDS,
	MAX_RESPONSE_BYTES,
	MAX_TIMEOUT_MS,
	METHODS,
	SCORE_KINDS,
	_parse_path,
)


class ExternalHTTPConfigMixin:
	# --- config ---------------------------------------------------------

	@classmethod
	def get_advanced_config_schema(cls) -> list[dict[str, Any]]:
		return [
			{
				"key": "endpoint_url",
				"label": "Endpoint URL",
				"type": "text",
				"default": "",
				"help_text": "HTTPS URL of the retrieval service. Private addresses are blocked unless the host is in site_config huf_external_http_allowed_hosts.",
			},
			{
				"key": "method",
				"label": "HTTP Method",
				"type": "select",
				"default": "POST",
				"options": list(METHODS),
				"help_text": "GET sends the request template as query parameters.",
			},
			{
				"key": "auth_type",
				"label": "Authentication",
				"type": "select",
				"default": "none",
				"options": list(AUTH_TYPES),
				"help_text": "The credential is the 'External Secret' field of the source.",
			},
			{
				"key": "auth_header_name",
				"label": "Auth Header Name",
				"type": "text",
				"default": "X-API-Key",
				"visible_when": {"auth_type": "header"},
			},
			{
				"key": "auth_username",
				"label": "Basic Auth Username",
				"type": "text",
				"default": "",
				"visible_when": {"auth_type": "basic"},
			},
			{
				"key": "timeout_ms",
				"label": "Timeout (ms)",
				"type": "number",
				"default": DEFAULT_TIMEOUT_MS,
				"min": 100,
				"max": MAX_TIMEOUT_MS,
			},
			{
				"key": "max_response_bytes",
				"label": "Max Response Size (bytes)",
				"type": "number",
				"default": DEFAULT_MAX_RESPONSE_BYTES,
				"min": 1024,
				"max": MAX_RESPONSE_BYTES,
			},
			{
				"key": "request_template",
				"label": "Request Template (JSON)",
				"type": "text",
				"default": '{"query": "{query}", "top_k": "{top_k}"}',
				"help_text": "Placeholders: {query} {top_k} {filters} {user}.",
			},
			{
				"key": "response_mapping",
				"label": "Response Mapping (JSON)",
				"type": "text",
				"default": '{"results": "$.results", "content": "$.text", "score": "$.score"}',
				"help_text": "JSONPath for results (list), content (required), and optional score, title, url, id, metadata.",
			},
			{
				"key": "score_kind",
				"label": "Score Kind",
				"type": "select",
				"default": "unknown",
				"options": list(SCORE_KINDS),
			},
			{
				"key": "filter_operators",
				"label": "Supported Filter Operators",
				"type": "text",
				"default": "[]",
				"help_text": 'JSON list of operators the service honours, e.g. ["eq", "in"]. Empty means filters are rejected.',
			},
			{
				"key": "forward_identity",
				"label": "Forward Identity Fields",
				"type": "text",
				"default": "[]",
				"help_text": "JSON list from user, roles, source, run_id. Sent as the {user} placeholder only.",
			},
			{
				"key": "audit_identity",
				"label": "Audit Forwarded Identity",
				"type": "boolean",
				"default": False,
			},
		]

	@staticmethod
	def _as_obj(value: Any, name: str, kinds: tuple) -> Any:
		if isinstance(value, str):
			try:
				value = json.loads(value) if value.strip() else None
			except json.JSONDecodeError as exc:
				raise ValueError(f"{name} is not valid JSON: {exc.msg}") from exc
		if value is not None and not isinstance(value, kinds):
			raise ValueError(f"{name} must be a {kinds[0].__name__}")
		return value

	@classmethod
	def validate_config(cls, config: dict[str, Any]) -> dict[str, Any]:
		"""Return the normalised config or raise ``ValueError`` with an actionable message."""
		cfg = dict(config or {})
		url = str(cfg.get("endpoint_url") or "").strip()
		parsed = urlparse(url)
		if parsed.scheme not in ("http", "https") or not parsed.hostname:
			raise ValueError("endpoint_url must be an http(s) URL with a host")
		if parsed.username or parsed.password:
			raise ValueError("endpoint_url must not embed credentials; use the External Secret field")
		method = str(cfg.get("method") or "POST").upper()
		if method not in METHODS:
			raise ValueError(f"method must be one of: {', '.join(METHODS)}")
		auth = str(cfg.get("auth_type") or "none")
		if auth not in AUTH_TYPES:
			raise ValueError(f"auth_type must be one of: {', '.join(AUTH_TYPES)}")
		try:
			timeout = int(cfg.get("timeout_ms") or DEFAULT_TIMEOUT_MS)
			max_bytes = int(cfg.get("max_response_bytes") or DEFAULT_MAX_RESPONSE_BYTES)
		except (TypeError, ValueError) as exc:
			raise ValueError("timeout_ms and max_response_bytes must be integers") from exc
		if not 100 <= timeout <= MAX_TIMEOUT_MS:
			raise ValueError(f"timeout_ms must be between 100 and {MAX_TIMEOUT_MS}")
		if not 1024 <= max_bytes <= MAX_RESPONSE_BYTES:
			raise ValueError(f"max_response_bytes must be between 1024 and {MAX_RESPONSE_BYTES}")

		template = cls._as_obj(cfg.get("request_template"), "request_template", (dict,))
		if template is None:
			template = {"query": "{query}", "top_k": "{top_k}"}
		if not any(ph in json.dumps(template) for ph in ("{query}",)):
			raise ValueError("request_template must contain the {query} placeholder")

		mapping = cls._as_obj(cfg.get("response_mapping"), "response_mapping", (dict,))
		if not mapping:
			raise ValueError("response_mapping is required (needs at least 'results' and 'content')")
		for key in ("results", "content"):
			if not mapping.get(key):
				raise ValueError(f"response_mapping.{key} is required")
		for key, path in mapping.items():
			if key not in ("results", "content", "score", "title", "url", "id", "metadata"):
				raise ValueError(f"response_mapping has unknown key {key!r}")
			try:
				_parse_path(path)
			except ValueError as exc:
				raise ValueError(f"response_mapping.{key}: {exc}") from exc

		ops = cls._as_obj(cfg.get("filter_operators"), "filter_operators", (list,)) or []
		bad = sorted({str(o) for o in ops} - OPERATORS)
		if bad:
			raise ValueError(f"filter_operators has unknown operators: {', '.join(bad)}")
		ident = cls._as_obj(cfg.get("forward_identity"), "forward_identity", (list,)) or []
		bad = sorted({str(i) for i in ident} - set(IDENTITY_FIELDS))
		if bad:
			raise ValueError(f"forward_identity has unknown fields: {', '.join(bad)}")
		kind = str(cfg.get("score_kind") or "unknown")
		if kind not in SCORE_KINDS:
			raise ValueError(f"score_kind must be one of: {', '.join(SCORE_KINDS)}")

		cfg.update(
			endpoint_url=url,
			method=method,
			auth_type=auth,
			timeout_ms=timeout,
			max_response_bytes=max_bytes,
			request_template=template,
			response_mapping=mapping,
			filter_operators=[str(o) for o in ops],
			forward_identity=[str(i) for i in ident],
			score_kind=kind,
			audit_identity=bool(cfg.get("audit_identity")),
		)
		return cfg
