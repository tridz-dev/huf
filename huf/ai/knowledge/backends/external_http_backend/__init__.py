# Copyright (c) 2025, Huf and contributors
# For license information, please see license.txt

"""Read-only external HTTP knowledge backend (``knowledge_type="external_http"``).

Queries a retrieval service you already run over HTTP and maps its JSON answer to
``ChunkResult``. Nothing is indexed locally: ``add_chunks`` / ``delete_chunks`` / ``clear``
raise ``NotSupportedError`` and ``read_only`` is True.

Configuration lives in the source's ``advanced_config`` JSON (see
``get_advanced_config_schema``); the credential lives in the ``external_secret``
Password field of the Knowledge Source, never in the JSON.

Security
	* SSRF: the host is resolved ONCE, every address must be public (unless the host is
	  listed in ``site_config["huf_external_http_allowed_hosts"]``) and the connection is
	  pinned to those addresses (anti DNS-rebinding).
	* Redirects are never followed; a 3xx answer is an error.
	* Response size and time are capped; secrets are masked in every message.
	* The user's identity is forwarded only for fields listed in ``forward_identity``;
	  with ``audit_identity`` the forwarded field NAMES are logged for each call.
"""

import json
import time
from typing import Any
from urllib.parse import urlparse

import frappe
from frappe import _

from huf.ai.knowledge.filters import (
	NO_FILTERS,
	FilterCapabilities,
	FilterSpec,
	check_supported,
	combine_scope,
)
from huf.ai.outbound.ssrf import _close_response, _send

from .. import ChunkResult, KnowledgeBackend
from .config_mixin import ExternalHTTPConfigMixin
from .helpers import (  # noqa: F401  (re-exported: tests and the MCP backend import these from here)
	ALLOWED_HOSTS_CONF,
	AUTH_TYPES,
	DEFAULT_MAX_RESPONSE_BYTES,
	DEFAULT_TIMEOUT_MS,
	ExternalHTTPError,
	IDENTITY_FIELDS,
	MAX_RESPONSE_BYTES,
	MAX_TIMEOUT_MS,
	METHODS,
	NotSupportedError,
	PLACEHOLDERS,
	SCORE_KINDS,
	_PLACEHOLDER_RE,
	_SECRET_FIELD,
	_TOKEN_RE,
	_allowed_hosts,
	_first,
	_mask,
	_node_to_dict,
	_parse_path,
	_resolve,
	_substitute,
	jsonpath_get,
	spec_to_dict,
)



class ExternalHTTPBackend(ExternalHTTPConfigMixin, KnowledgeBackend):
	"""Read-only retrieval through a configured HTTP endpoint."""

	read_only = True
	score_kind = "unknown"

	def __init__(self):
		self.knowledge_source: str | None = None
		self.config: dict[str, Any] = {}
		self._initialized = False
		self._secret = ""
		self.score_kind = "unknown"

	# --- lifecycle ------------------------------------------------------

	def initialize(self, knowledge_source: str, config: dict[str, Any]) -> None:
		try:
			self.config = self.validate_config(config)
		except ValueError as exc:
			frappe.throw(_("External HTTP source '{0}': {1}").format(knowledge_source, str(exc)))
		self.knowledge_source = knowledge_source
		self.score_kind = self.config["score_kind"]
		self._secret = self._load_secret(knowledge_source)
		if self.config["auth_type"] != "none" and not self._secret:
			frappe.throw(
				_("External HTTP source '{0}' uses {1} authentication but 'External Secret' is empty").format(
					knowledge_source, self.config["auth_type"]
				)
			)
		self._initialized = True

	@staticmethod
	def _load_secret(knowledge_source: str) -> str:
		try:
			return (
				frappe.get_doc("Knowledge Source", knowledge_source).get_password(
					_SECRET_FIELD, raise_exception=False
				)
				or ""
			)
		except Exception:
			return ""

	def _require_init(self):
		if not self._initialized:
			from . import BackendNotInitializedError

			raise BackendNotInitializedError()

	# --- read-only writes -------------------------------------------------

	def add_chunks(self, chunks: list[dict[str, Any]]) -> int:
		raise NotSupportedError(
			"external_http sources are read-only; content is managed by the remote service"
		)

	def delete_chunks(self, input_id: str) -> int:
		raise NotSupportedError("external_http sources are read-only")

	def clear(self) -> None:
		raise NotSupportedError("external_http sources are read-only")

	def get_stats(self) -> dict[str, Any]:
		host = urlparse(self.config.get("endpoint_url", "")).hostname
		return {
			"backend_type": "external_http",
			"read_only": True,
			"endpoint_host": host,
			"chunk_count": 0,
			"size_bytes": 0,
		}

	# --- filters ----------------------------------------------------------

	def filter_capabilities(self) -> FilterCapabilities:
		ops = frozenset(self.config.get("filter_operators") or ())
		if not ops:
			return NO_FILTERS
		return FilterCapabilities(operators=ops, supports_or=True, supports_not=True)

	def search_with_filter(self, query: str, top_k: int = 5, spec: Any = None, scope: Any = None):
		combined = combine_scope(scope, spec)
		check_supported(combined, self.filter_capabilities(), type(self).__name__)
		return self._search(query, top_k, spec_to_dict(combined))

	# --- search -----------------------------------------------------------

	def search(self, query: str, top_k: int = 5, filters: dict[str, Any] | None = None) -> list[ChunkResult]:
		spec = FilterSpec.parse(filters)
		check_supported(spec, self.filter_capabilities(), type(self).__name__)
		return self._search(query, top_k, spec_to_dict(spec))

	def _identity(self) -> tuple[dict[str, Any], list[str]]:
		wanted = self.config.get("forward_identity") or []
		available = {
			"user": frappe.session.user,
			"roles": list(frappe.get_roles()),
			"source": self.knowledge_source,
			"run_id": frappe.local.flags.get("huf_run_id") if getattr(frappe.local, "flags", None) else None,
		}
		sent = {k: available[k] for k in IDENTITY_FIELDS if k in wanted}
		return sent, list(sent)

	def _auth(self) -> tuple[dict[str, str], Any]:
		kind = self.config["auth_type"]
		if kind == "bearer":
			return {"Authorization": f"Bearer {self._secret}"}, None
		if kind == "header":
			return {self.config.get("auth_header_name") or "X-API-Key": self._secret}, None
		if kind == "basic":
			return {}, (self.config.get("auth_username") or "", self._secret)
		return {}, None

	def _request(self, values: dict[str, Any]) -> Any:
		cfg = self.config
		url = cfg["endpoint_url"]
		payload = _substitute(cfg["request_template"], values)
		headers, auth = self._auth()
		headers["Accept"] = "application/json"
		timeout = cfg["timeout_ms"] / 1000.0
		max_bytes = cfg["max_response_bytes"]
		kwargs: dict[str, Any] = {
			"headers": headers,
			"auth": auth,
			"timeout": (timeout, timeout),
			"allow_redirects": False,
			"stream": True,
		}
		if cfg["method"] == "GET":
			kwargs["params"] = {
				k: v if isinstance(v, str | int | float) else json.dumps(v, default=str)
				for k, v in payload.items()
				if v is not None
			}
		else:
			kwargs["json"] = payload
		secrets = (self._secret,)
		deadline = time.monotonic() + timeout
		response = None
		try:
			ips = _resolve(url)
			response = _send(cfg["method"], url, ips, **kwargs)
			if 300 <= response.status_code < 400:
				raise ExternalHTTPError(f"Redirect ({response.status_code}) not followed")
			if response.status_code >= 400:
				raise ExternalHTTPError(f"HTTP {response.status_code} from external service")
			body = bytearray()
			for part in response.iter_content(chunk_size=8192):
				body.extend(part)
				if len(body) > max_bytes:
					raise ExternalHTTPError(f"Response exceeds {max_bytes} bytes")
				if time.monotonic() > deadline:
					raise ExternalHTTPError("Response timed out")
			try:
				return json.loads(bytes(body).decode("utf-8"))
			except (UnicodeDecodeError, json.JSONDecodeError) as exc:
				raise ExternalHTTPError("Response is not valid JSON") from exc
		except ExternalHTTPError as exc:
			raise ExternalHTTPError(_mask(str(exc), *secrets)) from None
		except Exception as exc:
			raise ExternalHTTPError(_mask(f"Request failed: {type(exc).__name__}: {exc}", *secrets)) from None
		finally:
			if response is not None:
				_close_response(response)

	def _search(self, query: str, top_k: int, filters: dict) -> list[ChunkResult]:
		self._require_init()
		if not query or not str(query).strip():
			return []
		identity, forwarded = self._identity()
		if self.config.get("audit_identity"):
			frappe.logger().info(
				f"external_http audit: source={self.knowledge_source} forwarded_identity_fields={forwarded}"
			)
		data = self._request(
			{"query": query, "top_k": int(top_k), "filters": filters or {}, "user": identity}
		)
		return self._map_results(data, int(top_k))

	def _map_results(self, data: Any, top_k: int) -> list[ChunkResult]:
		m = self.config["response_mapping"]
		found = jsonpath_get(data, m["results"])
		items = found[0] if len(found) == 1 and isinstance(found[0], list) else found
		results: list[ChunkResult] = []
		for idx, item in enumerate(items):
			content = _first(item, m["content"])
			if content is None or not str(content).strip():
				continue
			raw_score = _first(item, m.get("score"))
			try:
				score = float(raw_score) if raw_score is not None else 0.0
			except (TypeError, ValueError):
				score = 0.0
			meta = _first(item, m.get("metadata"))
			meta = dict(meta) if isinstance(meta, dict) else {}
			url = _first(item, m.get("url"))
			ident = _first(item, m.get("id"))
			title = _first(item, m.get("title"))
			if url:
				meta.setdefault("source_url", str(url))
			results.append(
				ChunkResult(
					chunk_id=str(ident) if ident is not None else f"{self.knowledge_source}:{idx}",
					text=str(content),
					title=str(title) if title is not None else None,
					score=score,
					source=self.knowledge_source,
					metadata=meta or None,
					ref=str(url) if url else None,
					score_kind=self.score_kind,
				)
			)
		results.sort(key=lambda r: r.score, reverse=True) if self.score_kind != "distance" else results.sort(
			key=lambda r: r.score
		)
		return results[:top_k]

	# --- health -----------------------------------------------------------

	def test_connection(self) -> tuple[bool, str]:
		"""Send one probe query; never writes anything."""
		try:
			self._require_init()
			self._search("connection test", 1, {})
			return (True, "Connected")
		except Exception as exc:
			return (False, _mask(str(exc), self._secret))

	def health_check(self) -> tuple[bool, str]:
		return self.test_connection() if self._initialized else (False, "Backend not initialized")
