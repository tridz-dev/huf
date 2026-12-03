"""Constants, JSONPath, templating and SSRF-safe resolution for the external HTTP backend."""

import json
import re
import socket
from typing import Any
from urllib.parse import urlparse

import frappe

from huf.ai.knowledge.filters import (
	FilterSpec,
	Leaf,
)
from huf.ai.outbound.ssrf import resolve_public_ips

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
