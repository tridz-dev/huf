"""MCP Server applier (`kind: McpServer`).

Credentials are never accepted inline: `spec.auth.secretRef` is either a site-config key (`huf_...`) or a
one-use `stash://` reference (see `huf.api.v1.config.secret_refs`). The value is copied into the encrypted
Password field at apply time. Plan output only ever shows the key name or `<from stash>`.
"""

from __future__ import annotations

import hashlib

import frappe

from huf.api.v1.config import differ, ledger, schemas, secret_refs
from huf.api.v1.config.appliers.base import Applier
from huf.api.v1.config.schemas import FieldSpec
from huf.api.v1.errors import ValidationError

STR, INT, BOOL = FieldSpec("str"), FieldSpec("int"), FieldSpec("bool")
SECRET_PREFIX = secret_refs.SITE_CONFIG_PREFIX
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
				"properties": {
					"secretRef": {
						"type": "string",
						"description": "A site-config key starting with huf_, or stash://<credentials_ref> (one use).",
					}
				},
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
			secret_refs.parse(label, ref, check_site_prefix=False)  # the site-key rule is a plan error, see prepare
			if spec.get("auth_type", "none") not in _AUTH_TYPES_WITH_SECRET:
				raise ValidationError(
					f"{label}: spec.auth.secretRef needs auth_type to be one of "
					f"{', '.join(_AUTH_TYPES_WITH_SECRET)}."
				)

	def _ref(self, manifest, check_site_prefix: bool = True) -> secret_refs.SecretRef | None:
		raw = (manifest.spec.get("auth") or {}).get("secretRef")
		return secret_refs.parse(manifest.label, raw, check_site_prefix) if raw else None

	def secret_fingerprint(self, manifest):
		ref = self._ref(manifest, check_site_prefix=False)
		return hashlib.sha256(ref.raw.encode()).hexdigest()[:32] if ref else None

	def _needs_secret(self, manifest, ref: secret_refs.SecretRef) -> bool:
		"""Must this apply deliver the secret? A stash only when its reference is new, site config on any drift."""
		if not frappe.db.exists(self.doctype, manifest.name):
			return True
		if ref.is_stash:
			return ledger.stored_secret(manifest.kind, manifest.name) != self.secret_fingerprint(manifest)
		return ledger.stored_hash(manifest.kind, manifest.name) != differ.content_hash(
			manifest.kind, manifest.name, manifest.spec
		)

	def create_changes(self, manifest):
		changes = super().create_changes(manifest)
		if ref := self._ref(manifest, check_site_prefix=False):
			changes.append({"field": "auth.secretRef", "from": None, "to": ref.display})
		return changes

	def extra_changes(self, live, manifest, stored_hash, new_hash):
		ref = self._ref(manifest, check_site_prefix=False)
		if ref and self._needs_secret(manifest, ref):
			return [{"field": "auth.secretRef", "from": None, "to": ref.display}]
		return []

	def prepare(self, manifest):
		ref = self._ref(manifest)
		if ref and self._needs_secret(manifest, ref):
			secret_refs.check_available(manifest.label, ref)

	def after_build(self, doc, manifest):
		ref = self._ref(manifest)
		if ref and self._needs_secret(manifest, ref):
			doc.auth_header_value = secret_refs.resolve_value(manifest.label, ref)
