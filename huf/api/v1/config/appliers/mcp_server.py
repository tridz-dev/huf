"""MCP Server applier (`kind: McpServer`).

Credentials are never accepted inline: `spec.auth.secretRef` names a key in
the site config whose value is copied into the encrypted Password field at
apply time. Plan output only ever shows the reference name.
"""

from __future__ import annotations

import frappe

from huf.api.v1.config import schemas
from huf.api.v1.config.appliers.base import Applier
from huf.api.v1.config.schemas import FieldSpec
from huf.api.v1.errors import ValidationError

STR, INT, BOOL = FieldSpec("str"), FieldSpec("int"), FieldSpec("bool")
SECRET_PREFIX = "huf_"
_AUTH_TYPES_WITH_SECRET = ("api_key", "bearer_token", "custom_header")


class McpServerApplier(Applier):
	kind = "McpServer"
	doctype = "MCP Server"
	name_field = "server_name"
	scalars = {
		"description": STR,
		"enabled": BOOL,
		"tool_namespace": STR,
		"timeout_seconds": INT,
		"transport_type": FieldSpec("str", ("http", "sse")),
		"server_url": STR,
		"auth_type": FieldSpec("str", ("none", "api_key", "bearer_token", "custom_header")),
		"auth_header_name": STR,
	}
	create_defaults = {"transport_type": "http", "auth_type": "none", "enabled": 1}
	hash_gated = True

	def allowed_keys(self):
		return super().allowed_keys() | {"auth"}

	def extra_schema_properties(self):
		return {
			"auth": {
				"type": "object",
				"description": "Credential reference. Credentials are never inline.",
				"properties": {"secretRef": {"type": "string", "description": "A site-config key starting with huf_."}},
				"required": ["secretRef"],
				"additionalProperties": False,
			}
		}

	def validate(self, manifest):
		super().validate(manifest)
		spec, label = manifest.spec, manifest.label
		auth = spec.get("auth")
		if auth is not None:
			if not isinstance(auth, dict):
				raise ValidationError(f"{label}: spec.auth must be an object.")
			schemas.check_unknown_keys(label, "spec.auth", auth, {"secretRef"})
			ref = auth.get("secretRef")
			if not isinstance(ref, str) or not ref.strip():
				raise ValidationError(f"{label}: spec.auth.secretRef must be a non-empty string.")
			if spec.get("auth_type", "none") not in _AUTH_TYPES_WITH_SECRET:
				raise ValidationError(
					f"{label}: spec.auth.secretRef needs auth_type to be one of "
					f"{', '.join(_AUTH_TYPES_WITH_SECRET)}."
				)

	def _secret_ref(self, manifest) -> str | None:
		return (manifest.spec.get("auth") or {}).get("secretRef")

	def create_changes(self, manifest):
		changes = super().create_changes(manifest)
		if ref := self._secret_ref(manifest):
			changes.append({"field": "auth.secretRef", "from": None, "to": ref})
		return changes

	def extra_changes(self, live, manifest, stored_hash, new_hash):
		ref = self._secret_ref(manifest)
		if ref and stored_hash != new_hash:
			return [{"field": "auth.secretRef", "from": None, "to": ref}]
		return []

	def prepare(self, manifest):
		if not (ref := self._secret_ref(manifest)):
			return
		if not ref.startswith(SECRET_PREFIX):
			raise ValidationError(
				f"{manifest.label}: secretRef '{ref}' must start with '{SECRET_PREFIX}' "
				"(core site config keys cannot be referenced)."
			)
		value = frappe.conf.get(ref)
		if not value or not isinstance(value, str):
			raise ValidationError(f"{manifest.label}: secretRef '{ref}' is not set in the site config.")

	def after_build(self, doc, manifest):
		if ref := self._secret_ref(manifest):
			doc.auth_header_value = frappe.conf.get(ref)
