"""Declarative applier base: one subclass per manifest kind.

An applier maps a manifest spec onto one Frappe DocType. Scalar spec keys
are Frappe fieldnames; child tables are exposed as lists under a spec key.
Only fields present in the spec are managed, so re-applying never clobbers
fields the manifest does not mention. Writes always use the caller's own
permissions (no `ignore_permissions`).
"""

from __future__ import annotations

import frappe

from huf.api.v1.config import differ, schemas
from huf.api.v1.config.schemas import FieldSpec, Manifest, TableSpec


class Applier:
	kind: str = ""
	doctype: str = ""
	name_field: str = ""  # fieldname that carries metadata.name on create
	scalars: dict[str, FieldSpec] = {}
	tables: dict[str, TableSpec] = {}
	create_defaults: dict = {}
	# When True a stored-hash mismatch counts as drift even if no field differs
	# (used for values that are written but never read back, e.g. secrets).
	hash_gated: bool = False
	# True for kinds whose apply reaches a third party (a template submitted to Meta, a form published).
	# The engine runs them after every local write. `create` / `update` may return a dict with an
	# `operation_id`; the item is then reported as `submitted` and completed later.
	external: bool = False
	# True for kinds whose write commits the transaction (MariaDB DDL: a table is created or altered). Savepoints taken before
	# it are gone afterwards, so an atomic apply can only roll back what was written after the last such item.
	commits: bool = False
	# True for kinds that receive inbound webhooks (a gateway). While an apply creates one, its webhook answers 503 +
	# Retry-After so a message sent before the rest of the bundle exists is redelivered, not lost.
	holds_inbound: bool = False
	# True for kinds whose whole live state is their own record (its `modified` moves on every change): a plan may then
	# skip their checks for a manifest the ledger shows unchanged (see `config/unchanged.py`).
	skip_unchanged: bool = False

	# --- permissions --------------------------------------------------------

	def check_permission(self, action: str, manifest: Manifest | None = None, doc=None) -> bool:
		"""May the caller `create`, `read`, `write` or `delete` this resource?

		The default is the DocType's Frappe permission for the caller. A kind whose write goes through a
		service layer with its own gate overrides this (for example with a capability check) and keeps the
		rule that the caller, never the engine, is the one being checked.
		"""
		if action == "create":
			return bool(frappe.has_permission(self.doctype, "create"))
		return bool(frappe.has_permission(self.doctype, action, doc=doc))

	# --- identity -----------------------------------------------------------

	def locate(self, name: str) -> str | None:
		"""The live document name for a manifest name, or None when it does not exist yet.

		The default is that they are the same. A kind whose DocType has a generated name (a Solution) finds its
		document through the ledger instead, so the manifest name stays the natural key.
		"""
		return name if frappe.db.exists(self.doctype, name) else None

	def locate_manifest(self, manifest: Manifest) -> str | None:
		"""Like `locate`, for a kind whose natural key needs more than the name (a template: gateway, name and language)."""
		return self.locate(manifest.name)

	def doctype_for(self, docname: str) -> str:
		"""The DocType holding `docname`. One per kind by default; a kind with two backends (a template kept by
		frappe_whatsapp or by Huf's own store) answers per document."""
		return self.doctype

	def docname_of(self, outcome, manifest: Manifest) -> str:
		"""The name of the document `create` / `update` produced (for the ledger)."""
		if isinstance(outcome, dict):
			return outcome.get("docname") or manifest.name  # an external item names its document in the result
		return getattr(outcome, "name", None) or manifest.name

	# --- secrets ------------------------------------------------------------

	def secret_fingerprint(self, manifest: Manifest) -> str | None:
		"""Identity of the secret reference this manifest delivers, kept in the ledger (never a secret)."""
		return None

	# --- schema -------------------------------------------------------------

	def extra_schema_properties(self) -> dict:
		"""JSON Schema for spec keys that are not plain scalars or tables (e.g. a secret reference)."""
		return {}

	# --- validation ---------------------------------------------------------

	def allowed_keys(self) -> set[str]:
		return set(self.scalars) | set(self.tables)

	def validate(self, manifest: Manifest) -> None:
		spec, label = manifest.spec, manifest.label
		schemas.check_unknown_keys(label, "spec", spec, self.allowed_keys())
		schemas.validate_scalars(label, spec, self.scalars)
		for key, table in self.tables.items():
			if key in spec:
				schemas.validate_table(label, key, spec[key], table)

	def references(self, manifest: Manifest) -> list[tuple[str, str, str]]:
		"""`(manifest kind, doctype, docname)` this spec points at."""
		refs = []
		for key, table in self.tables.items():
			if table.ref_kind:
				for row in manifest.spec.get(key, []):
					refs.append((table.ref_kind, REF_DOCTYPES[table.ref_kind], row[table.key]))
		return refs

	def issues(self, manifest: Manifest, siblings=frozenset()) -> list[dict]:
		"""Findings about the manifest that plan reports without writing: `{path, code, message, severity}`.

		`path` is a JSON pointer into the manifest's `spec`. Any `error` makes the item an error (so an atomic apply
		does not start); `warning` is shown only. The default is none; kinds with a validator in the service layer
		(flows, templates) return its findings here, so plan is the validator. `siblings` is the set of
		`(kind, name)` keys in the same request, for checks that depend on a resource being created alongside.
		"""
		return []

	# --- desired state ------------------------------------------------------

	def desired_scalars(self, manifest: Manifest) -> dict:
		return {k: v for k, v in manifest.spec.items() if k in self.scalars}

	def desired_tables(self, manifest: Manifest) -> dict[str, list[dict]]:
		out = {}
		for key, table in self.tables.items():
			if key in manifest.spec:
				out[key] = [{**table.defaults, **row} for row in manifest.spec[key]]
		return out

	# --- diff ---------------------------------------------------------------

	def create_changes(self, manifest: Manifest) -> list[dict]:
		changes = [{"field": k, "from": None, "to": v} for k, v in self.desired_scalars(manifest).items()]
		for key, rows in self.desired_tables(manifest).items():
			table = self.tables[key]
			changes.append({"field": key, "from": [], "to": [r[table.key] for r in rows]})
		return changes

	def diff(self, live, manifest: Manifest) -> list[dict]:
		changes = differ.diff_scalars(live, self.desired_scalars(manifest))
		for key, rows in self.desired_tables(manifest).items():
			table = self.tables[key]
			keys = sorted({k for row in rows for k in row}) or [table.key]
			entry = differ.diff_table(live.get(table.fieldname), rows, table.key, keys)
			if entry:
				changes.append({"field": key, **entry})
		return changes

	def extra_changes(self, live, manifest: Manifest, stored_hash: str | None, new_hash: str) -> list[dict]:
		return []

	# --- writes -------------------------------------------------------------

	def prepare(self, manifest: Manifest) -> None:
		"""Hook to resolve out-of-band values (e.g. secrets) before any write."""

	def _set_tables(self, doc, manifest: Manifest) -> None:
		for key, rows in self.desired_tables(manifest).items():
			table = self.tables[key]
			doc.set(table.fieldname, [])
			for row in rows:
				doc.append(table.fieldname, row)

	def after_build(self, doc, manifest: Manifest) -> None:
		"""Hook for kind-specific fields applied to both create and update."""

	def create(self, manifest: Manifest):
		values = {"doctype": self.doctype, **self.create_defaults, **self.desired_scalars(manifest)}
		if self.name_field:
			values[self.name_field] = manifest.name
		doc = frappe.get_doc(values)
		self._set_tables(doc, manifest)
		self.after_build(doc, manifest)
		doc.insert()
		return doc

	def update(self, doc, manifest: Manifest):
		for fieldname, value in self.desired_scalars(manifest).items():
			doc.set(fieldname, value)
		self._set_tables(doc, manifest)
		self.after_build(doc, manifest)
		doc.save()
		return doc


	# --- removal (prune) ----------------------------------------------------

	def delete(self, docname: str) -> None:
		"""Remove the live resource. Runs with the caller's permissions."""
		frappe.delete_doc(self.doctype, docname)

	def unlink(self, docname: str) -> None:
		"""Stop managing the resource without deleting it (used for external kinds unless `pruneExternal`)."""


# manifest kind -> DocType, for reference checks across kinds
REF_DOCTYPES = {
	"Skill": "Skill",
	"McpServer": "MCP Server",
	"KnowledgeSource": "Knowledge Source",
	"Agent": "Agent",
}
