"""Keep Knowledge Source secrets out of the database column that list, report and export reads can see.

``advanced_config`` only ever stores the masked JSON. The real secret values are kept encrypted in the
password store (``__Auth``) under ``FIELD``, which no list, report, export or REST read can select.
Backends get the full config through ``full_advanced_config``.
"""

from __future__ import annotations

import json

import frappe
from frappe import _
from frappe.utils.password import get_decrypted_password, remove_encrypted_password, set_encrypted_password

from huf.ai.knowledge.api.secret_mask import (
	CHANGE_SERVER_MESSAGE,
	PLACEHOLDER,
	is_server_key,
	join_secrets,
	merge_placeholders,
	server_change_keeps_secret,
	split_config,
)

FIELD = "advanced_secrets"
DOCTYPE = "Knowledge Source"


def load_secrets(name: str | None) -> dict:
	if not name:
		return {}
	try:
		raw = get_decrypted_password(DOCTYPE, name, fieldname=FIELD, raise_exception=False)
		data = json.loads(raw) if raw else {}
	except Exception:  # noqa: BLE001 - an unreadable store behaves like "no stored secrets"
		return {}
	return data if isinstance(data, dict) else {}


def full_advanced_config(source) -> str:
	"""The config with real secret values, for backends. Sources without a store (probe stand-ins) pass through."""
	text = getattr(source, "advanced_config", None) or "{}"
	if not isinstance(getattr(source, "name", None), str) or not hasattr(source, "get_advanced_secrets"):
		return text
	return join_secrets(text, source.get_advanced_secrets())


def before_validate(doc) -> None:
	"""Saving the placeholder keeps the stored secret; any other value replaces it. A moved server needs the key again."""
	if pgvector_server_moved_with_kept_password(doc):
		frappe.throw(_(CHANGE_SERVER_MESSAGE))
	if not doc.advanced_config:
		return
	old_full = "{}"
	if not doc.is_new():
		before = doc.get_doc_before_save()
		if before is not None:
			old_full = join_secrets(before.advanced_config, load_secrets(before.name))
	if server_change_keeps_secret(doc.advanced_config, old_full, _schema_defaults(doc.knowledge_type)):
		frappe.throw(_(CHANGE_SERVER_MESSAGE))
	doc.advanced_config = merge_placeholders(doc.advanced_config, old_full)


def _schema_defaults(knowledge_type) -> dict:
	try:
		from huf.ai.knowledge.backends import get_backend

		schema = get_backend(knowledge_type).get_advanced_config_schema()
	except Exception:  # noqa: BLE001 - an unknown type has no defaults
		return {}
	return {e["key"]: e.get("default") for e in schema if isinstance(e, dict) and "key" in e}


def before_save(doc) -> None:
	"""Put only the masked config in the column; hold the real values until they are written to the store."""
	masked, secrets = split_config(doc.advanced_config or "{}")
	doc.flags.advanced_secrets = secrets
	doc.advanced_config = masked


def on_update(doc) -> None:
	secrets = doc.flags.get("advanced_secrets")
	if secrets is None:
		return
	if secrets:
		set_encrypted_password(DOCTYPE, doc.name, json.dumps(secrets), fieldname=FIELD)
	else:
		remove_encrypted_password(DOCTYPE, doc.name, fieldname=FIELD)
	doc.flags.advanced_secrets = None


def pgvector_server_moved_with_kept_password(doc) -> bool:
	"""A saved pgvector host changed while the password is still the hidden stars."""
	if doc.is_new() or not doc.has_value_changed("pgvector_host"):
		return False
	value = doc.pgvector_password or ""
	return bool(value) and set(value) <= {"*"}
