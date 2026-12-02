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
import re
import socket
import time
from typing import Any
from urllib.parse import urlparse

import frappe
from frappe import _

from huf.ai.knowledge.filters import (
	NO_FILTERS,
	OPERATORS,
	FilterCapabilities,
	FilterSpec,
	Group,
	Leaf,
	check_supported,
	combine_scope,
)
from huf.ai.outbound.ssrf import _close_response, _send, resolve_public_ips

from . import ChunkResult, KnowledgeBackend

DEFAULT_TIMEOUT_MS = 5000
MAX_TIMEOUT_MS = 30000
DEFAULT_MAX_RESPONSE_BYTES = 1_000_000
MAX_RESPONSE_BYTES = 10_000_000
AUTH_TYPES = ("none", "bearer", "header", "basic")
METHODS = ("GET", "POST")
IDENTITY_FIELDS = ("user", "roles", "source", "run_id")
SCORE_KINDS = ("cosine", "distance", "bm25", "rrf", "rerank", "unknown")
ALLOWED_HOSTS_CONF = "huf_external_http_allowed_hosts"
PLACEHOLDERS = ("query", "top_k", "filters", "user")
_PLACEHOLDER_RE = re.compile(r"\{(query|top_k|filters|user)\}")
_SECRET_FIELD = "external_secret"


class NotSupportedError(NotImplementedError):
	"""The backend is read-only: this write operation is not available."""


class ExternalHTTPError(RuntimeError):
	"""Request to the external service failed (message is already secret-masked)."""


# --- minimal JSONPath ------------------------------------------------------

_TOKEN_RE = re.compile(r"""\.([A-Za-z0-9_\-]+)|\[(\*|-?\d+)\]|\[['"]([^'"]+)['"]\]""")


def _parse_path(path: str) -> list:
	"""Parse ``$.a.b[0].c[*]`` / ``a.b`` / ``$['a-b']`` into tokens (str key, int index, "*")."""
	if not isinstance(path, str) or not path.strip():
		raise ValueError("path is empty")
	text = path.strip()
	if text.startswith("$"):
		text = text[1:]
	elif not text.startswith("[") and not text.startswith("."):
		text = "." + text
	tokens: list = []
	pos = 0
	while pos < len(text):
		m = _TOKEN_RE.match(text, pos)
		if not m:
			raise ValueError(f"unsupported syntax at position {pos} of {path!r}")
		if m.group(1) is not None:
			tokens.append(m.group(1))
		elif m.group(2) is not None:
			tokens.append("*" if m.group(2) == "*" else int(m.group(2)))
		else:
			tokens.append(m.group(3))
		pos = m.end()
	return tokens


def jsonpath_get(data: Any, path: str) -> list:
	"""All values matched by ``path`` (an empty list when nothing matches)."""
	nodes = [data]
	for token in _parse_path(path):
		nxt = []
		for node in nodes:
			if token == "*":
				if isinstance(node, list):
					nxt.extend(node)
				elif isinstance(node, dict):
					nxt.extend(node.values())
			elif isinstance(token, int):
				if isinstance(node, list) and -len(node) <= token < len(node):
					nxt.append(node[token])
			elif isinstance(node, dict) and token in node:
				nxt.append(node[token])
		nodes = nxt
	return nodes


def _first(data: Any, path: str | None) -> Any:
	if not path:
		return None
	found = jsonpath_get(data, path)
	return found[0] if found else None


# --- helpers ---------------------------------------------------------------


def _mask(message: str, *secrets: str | None) -> str:
	text = str(message)
	for secret in secrets:
		if secret and len(secret) >= 4:
			text = text.replace(secret, "***")
	return text


def _node_to_dict(node) -> dict:
	if isinstance(node, Leaf):
		return {"field": node.field, "op": node.op, "value": node.value}
	if node.kind == "not":
		return {"not": _node_to_dict(node.children[0])}
	return {node.kind: [_node_to_dict(c) for c in node.children]}


def spec_to_dict(spec: FilterSpec) -> dict:
	"""Serialise a FilterSpec back to the documented JSON AST."""
	return {} if spec.is_empty else _node_to_dict(spec.root)


def _substitute(template: Any, values: dict[str, Any]) -> Any:
	"""Fill ``{query}``/``{top_k}``/``{filters}``/``{user}`` in a JSON template.

	A string that is exactly one placeholder keeps the value's type (int, dict...); a
	placeholder inside a longer string is replaced by its text form. Values are never
	re-scanned, so a query containing ``{user}`` is not expanded.
	"""
	if isinstance(template, dict):
		return {k: _substitute(v, values) for k, v in template.items()}
	if isinstance(template, list):
		return [_substitute(v, values) for v in template]
	if isinstance(template, str):
		whole = _PLACEHOLDER_RE.fullmatch(template)
		if whole:
			return values.get(whole.group(1))

		def repl(m):
			val = values.get(m.group(1))
			return val if isinstance(val, str) else json.dumps(val, default=str)

		return _PLACEHOLDER_RE.sub(repl, template)
	return template


def _allowed_hosts() -> set[str]:
	raw = frappe.conf.get(ALLOWED_HOSTS_CONF) or []
	if isinstance(raw, str):
		raw = [raw]
	return {str(h).strip().lower() for h in raw if str(h).strip()}


def _resolve(url: str) -> list[str]:
	"""Resolve once and return the addresses to pin; raise unless public or allowlisted."""
	host = (urlparse(url).hostname or "").lower()
	if host and host in _allowed_hosts() and urlparse(url).scheme in ("http", "https"):
		try:
			infos = socket.getaddrinfo(host, None)
		except socket.gaierror as exc:
			raise ExternalHTTPError(f"Cannot resolve hostname: {host}") from exc
		ips = list(dict.fromkeys(info[4][0] for info in infos))
		if not ips:
			raise ExternalHTTPError(f"Cannot resolve hostname: {host}")
		return ips
	ips, error = resolve_public_ips(url)
	if error:
		raise ExternalHTTPError(f"Blocked by SSRF guard: {error}")
	return ips


class ExternalHTTPBackend(KnowledgeBackend):
	"""Read-only retrieval through a configured HTTP endpoint."""

	read_only = True
	score_kind = "unknown"

	def __init__(self):
		self.knowledge_source: str | None = None
		self.config: dict[str, Any] = {}
		self._initialized = False
		self._secret = ""
		self.score_kind = "unknown"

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
