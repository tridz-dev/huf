# Copyright (c) 2025, Huf and contributors
# For license information, please see license.txt

"""Settings for the Couchbase backend: schema, parsing and validation.

Pure module (no Couchbase import) so it is unit-testable without the client library.
The password is read from the config the indexer builds (the secret store backs
``advanced_config``) or from the ``COUCHBASE_PASSWORD`` environment variable; it is
never part of ``repr()``, stats or error text.
"""

import os
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import frappe
from frappe import _

SCHEMES = ("couchbase", "couchbases")
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
SIMILARITIES = ("cosine", "dot_product", "l2_norm")
DEFAULT_SCOPE = "_default"
DEFAULT_TIMEOUT_S = 10
MAX_TIMEOUT_S = 120
# Couchbase names: letters, digits, '_', '%', '-'. Scopes/collections may not start with '_' or '%'
# (except the built-in _default scope). Buckets also allow '.'.
_BUCKET = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.%-]{0,99}$")
_KEYSPACE = re.compile(r"^[A-Za-z0-9-][A-Za-z0-9_%-]{0,250}$")
_INDEX = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,254}$")


def sanitize_name(raw: str, limit: int = 200) -> str:
	return re.sub(r"[^A-Za-z0-9_-]", "_", raw or "")[:limit]


@dataclass
class CouchbaseSettings:
	connection_string: str
	username: str
	bucket: str
	scope: str
	collection: str
	index_name: str
	similarity: str = "cosine"
	dimension: int = 1536
	timeout_s: int = DEFAULT_TIMEOUT_S
	auto_create: bool = True
	own_collection: bool = True  # False when the collection is an override that other sources may share
	password: str = field(default="", repr=False)

	def mask(self, text: str) -> str:
		"""Remove the password from text that may be shown to a user or logged."""
		return text.replace(self.password, "***") if self.password else text


def advanced_config_schema() -> list[dict[str, Any]]:
	return [
		{
			"key": "couchbase_connection_string",
			"label": "Connection String",
			"type": "text",
			"default": "couchbases://localhost",
			"help_text": (
				"couchbases://host (TLS, required for remote clusters and Capella) or couchbase://host. "
				"Plain couchbase:// is only accepted for localhost."
			),
		},
		{
			"key": "couchbase_username",
			"label": "Username",
			"type": "text",
			"default": "",
			"help_text": "Database user with access to the bucket and its search indexes.",
		},
		{
			"key": "couchbase_password",
			"label": "Password",
			"type": "text",
			"default": "",
			"secret": True,
			"help_text": (
				"Stored encrypted and never shown again. Leave empty to use the COUCHBASE_PASSWORD "
				"environment variable."
			),
		},
		{
			"key": "couchbase_bucket",
			"label": "Bucket",
			"type": "text",
			"default": "",
			"help_text": "Existing bucket that holds the knowledge data.",
		},
		{
			"key": "couchbase_scope",
			"label": "Scope",
			"type": "text",
			"default": DEFAULT_SCOPE,
			"help_text": "Scope inside the bucket. Defaults to _default.",
		},
		{
			"key": "couchbase_collection",
			"label": "Collection Override",
			"type": "text",
			"default": "",
			"help_text": (
				"Optional. Defaults to a collection per source (huf_<site>_<source>). A shared collection "
				"is safe: site and source filters are always applied."
			),
		},
		{
			"key": "couchbase_index_name",
			"label": "Search Index Name",
			"type": "text",
			"default": "",
			"help_text": "Optional. Defaults to <collection>_idx.",
		},
		{
			"key": "couchbase_similarity",
			"label": "Similarity",
			"type": "select",
			"default": "cosine",
			"options": list(SIMILARITIES),
			"help_text": (
				"Vector similarity used when HUF creates the search index. cosine needs Couchbase Server 8.0 "
				"or newer; on older servers choose dot_product or l2_norm."
			),
		},
		{
			"key": "couchbase_auto_create",
			"label": "Create Collection and Index",
			"type": "boolean",
			"default": True,
			"help_text": "Create the collection and vector search index when they are missing.",
		},
		{
			"key": "couchbase_timeout_s",
			"label": "Connect Timeout (seconds)",
			"type": "number",
			"default": DEFAULT_TIMEOUT_S,
			"min": 1,
			"max": MAX_TIMEOUT_S,
			"help_text": "How long to wait for the cluster before failing.",
		},
	]


def _text(config: dict[str, Any], key: str, default: str = "") -> str:
	value = config.get(key)
	return value.strip() if isinstance(value, str) else default


def _check_name(label: str, value: str, rule: re.Pattern) -> None:
	if not rule.match(value):
		frappe.throw(_("Couchbase {0} name '{1}' is invalid.").format(label, value))


def _check_connection_string(url: str, has_password: bool) -> None:
	parsed = urlparse(url)
	if parsed.scheme not in SCHEMES or not parsed.hostname:
		frappe.throw(_("Couchbase connection string must look like couchbases://host or couchbase://host"))
	hosts = [h.rsplit(":", 1)[0].strip("[]") for h in (parsed.netloc.rsplit("@", 1)[-1]).split(",")]
	if parsed.username or parsed.password:
		frappe.throw(_("Put the Couchbase username and password in their own fields, not in the connection string."))
	if has_password and parsed.scheme == "couchbase" and not all(h in LOCAL_HOSTS for h in hosts):
		frappe.throw(_("Refusing to send the Couchbase password without TLS to a remote host. Use couchbases://."))


def parse_settings(config: dict[str, Any], source: str, site: str) -> CouchbaseSettings:
	"""Validate ``config`` and return typed settings. Raises ``frappe.ValidationError``."""
	password = _text(config, "couchbase_password") or os.environ.get("COUCHBASE_PASSWORD", "")
	url = _text(config, "couchbase_connection_string", "couchbases://localhost")
	_check_connection_string(url, bool(password))
	username = _text(config, "couchbase_username")
	if not username:
		frappe.throw(_("Couchbase username is required"))
	bucket = _text(config, "couchbase_bucket")
	if not bucket:
		frappe.throw(_("Couchbase bucket is required"))
	scope = _text(config, "couchbase_scope", DEFAULT_SCOPE) or DEFAULT_SCOPE
	override = _text(config, "couchbase_collection")
	collection = override or sanitize_name(f"huf_{site}_{source}", 200)
	index_name = _text(config, "couchbase_index_name") or f"{collection}_idx"
	_check_name("bucket", bucket, _BUCKET)
	if scope != DEFAULT_SCOPE:
		_check_name("scope", scope, _KEYSPACE)
	_check_name("collection", collection, _KEYSPACE)
	_check_name("index", index_name, _INDEX)
	similarity = _text(config, "couchbase_similarity", "cosine") or "cosine"
	if similarity not in SIMILARITIES:
		frappe.throw(_("Couchbase similarity must be one of: {0}").format(", ".join(SIMILARITIES)))
	dimension = int(config.get("vector_dimension") or 1536)
	if dimension <= 0:
		frappe.throw(_("Couchbase vector dimension must be positive"))
	raw_timeout = config.get("couchbase_timeout_s")
	try:
		timeout = DEFAULT_TIMEOUT_S if raw_timeout in (None, "") else int(raw_timeout)
	except (TypeError, ValueError):
		frappe.throw(_("Couchbase connect timeout must be a number"))
	if not 1 <= timeout <= MAX_TIMEOUT_S:
		frappe.throw(_("Couchbase connect timeout must be between 1 and {0} seconds").format(MAX_TIMEOUT_S))
	auto = config.get("couchbase_auto_create")
	return CouchbaseSettings(
		connection_string=url,
		username=username,
		bucket=bucket,
		scope=scope,
		collection=collection,
		index_name=index_name,
		similarity=similarity,
		dimension=dimension,
		timeout_s=timeout,
		auto_create=True if auto in (None, "") else bool(auto),
		own_collection=not override,
		password=password,
	)
