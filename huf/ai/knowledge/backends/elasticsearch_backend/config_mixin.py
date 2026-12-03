"""Config schema, validation and index naming for the search-engine backends."""

import os
from typing import Any
from urllib.parse import urlparse

import frappe
from frappe import _

from .helpers import BACKEND_MODES, LOCAL_HOSTS, SCORE_KIND, VALID_INDEX_NAME, sanitize_index_name


class SearchEngineConfigMixin:
	# ------------------------------------------------------------------
	# Config
	# ------------------------------------------------------------------
	@classmethod
	def get_advanced_config_schema(cls) -> list[dict[str, Any]]:
		p, label = cls._prefix, cls._label
		schema = [
			{
				"key": f"{p}_url",
				"label": f"{label} URL",
				"type": "text",
				"default": cls._default_url,
				"help_text": f"{label} server URL (http(s)://host[:port]).",
			},
			{
				"key": f"{p}_auth",
				"label": "Authentication",
				"type": "select",
				"default": "none",
				"options": list(cls._auth_types),
				"help_text": "How to authenticate against the cluster.",
			},
			{
				"key": f"{p}_username",
				"label": "Username",
				"type": "text",
				"default": "",
				"visible_when": {f"{p}_auth": "basic"},
			},
			{
				"key": f"{p}_password",
				"label": "Password",
				"type": "text",
				"default": "",
				"help_text": (
					f"Stored in plaintext in Advanced Configuration; prefer the {p.upper()}_PASSWORD "
					"environment variable on shared systems. Credentials are only sent over HTTPS "
					"(or to localhost)."
				),
				"visible_when": {f"{p}_auth": "basic"},
			},
		]
		if "api_key" in cls._auth_types:
			schema.append(
				{
					"key": f"{p}_api_key",
					"label": "API Key",
					"type": "text",
					"default": "",
					"help_text": f"Encoded API key. The {p.upper()}_API_KEY environment variable is used if empty.",
					"visible_when": {f"{p}_auth": "api_key"},
				}
			)
		schema += cls._extra_schema()
		schema += [
			{
				"key": f"{p}_index",
				"label": "Index Name Override",
				"type": "text",
				"default": "",
				"help_text": (
					"Optional index name (lowercase letters, digits, '_', '-', '.'). Defaults to "
					"huf_<site>_<source>. A shared index is safe: site and source filters are always applied."
				),
			},
			{
				"key": f"{p}_search_mode",
				"label": "Search Mode",
				"type": "select",
				"default": "vector",
				"options": list(BACKEND_MODES),
				"help_text": (
					"vector = kNN cosine, lexical = BM25, hybrid = kNN + BM25 fused with "
					"reciprocal-rank fusion (finds exact-term matches a pure vector query misses)."
				),
			},
			{
				"key": f"{p}_verify_tls",
				"label": "Verify TLS",
				"type": "boolean",
				"default": True,
				"help_text": "Verify the server TLS certificate. Disable only for trusted self-signed setups.",
			},
			{
				"key": f"{p}_ca_certs",
				"label": "CA Certificate Path",
				"type": "text",
				"default": "",
				"help_text": "Optional path to a CA bundle for a private certificate authority.",
			},
		]
		return schema

	@classmethod
	def _extra_schema(cls) -> list[dict[str, Any]]:
		return []

	def _cfg(self, key: str, default: Any = "") -> Any:
		value = self.config.get(f"{self._prefix}_{key}")
		return default if value in (None, "") else value

	def _env(self, name: str) -> str:
		return os.environ.get(f"{self._prefix.upper()}_{name}", "")

	def _validate_config(self) -> None:
		self.url = str(self._cfg("url", self._default_url)).strip()
		self.cloud_id = str(self._cfg("cloud_id", "")).strip()
		self.auth = str(self._cfg("auth", "none")).strip()
		if self.auth not in self._auth_types:
			frappe.throw(
				_("{0} authentication must be one of: {1}").format(self._label, ", ".join(self._auth_types))
			)
		self.username = str(self._cfg("username", "")).strip()
		self.password = str(self._cfg("password", "") or self._env("PASSWORD"))
		self.api_key = str(self._cfg("api_key", "") or self._env("API_KEY")).strip()
		if not self.cloud_id:
			parsed = urlparse(self.url)
			if parsed.scheme not in ("http", "https") or not parsed.hostname:
				frappe.throw(_("{0} URL must be http(s)://host[:port]").format(self._label))
			if self.auth != "none" and parsed.scheme != "https" and parsed.hostname not in LOCAL_HOSTS:
				frappe.throw(
					_("Refusing to send {0} credentials over plain HTTP to a remote host. Use https.").format(
						self._label
					)
				)
		if self.auth == "basic" and not self.username:
			frappe.throw(_("{0} basic authentication requires a username").format(self._label))
		if self.auth == "api_key" and not self.api_key:
			frappe.throw(_("{0} API key authentication requires an API key").format(self._label))
		self.index_name = self._resolve_index_name()
		self.dimension = int(self.config.get("vector_dimension") or 1536)
		if self.dimension <= 0:
			frappe.throw(_("{0} vector dimension must be positive").format(self._label))
		verify = self._cfg("verify_tls", None)
		self.verify_tls = True if verify is None else bool(verify)
		self.ca_certs = str(self._cfg("ca_certs", "")).strip()
		self.search_mode = str(self._cfg("search_mode", "vector")).strip()
		if self.search_mode not in BACKEND_MODES:
			frappe.throw(
				_("{0} search mode must be one of: {1}").format(self._label, ", ".join(BACKEND_MODES))
			)

	def _resolve_index_name(self) -> str:
		override = str(self._cfg("index", "")).strip()
		name = override or sanitize_index_name(f"huf_{frappe.local.site}_{self.knowledge_source}")
		if not VALID_INDEX_NAME.match(name):
			frappe.throw(
				_("{0} index name '{1}' is invalid. Use lowercase letters, digits, '_', '-' or '.'.").format(
					self._label, name
				)
			)
		return name

	@property
	def score_kind(self) -> str:
		return SCORE_KIND[self.search_mode]

	def _secrets(self) -> tuple:
		return (self.password, self.api_key)
