"""Manifest envelope parsing and field-spec validation for plan/apply.

A manifest is `{apiVersion: huf.dev/v1, kind, metadata: {name}, spec}`.
Requests carry one or more manifests as a JSON list (`manifests`), a single
object (`manifest`) or a YAML string (`yaml`, multi-document allowed).
Everything here is pure (no database access) so it is unit-testable
without a bench.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

import yaml

from huf.api.v1.errors import ValidationError

API_VERSION = "huf.dev/v1"
MAX_MANIFESTS = 100
MAX_PAYLOAD_CHARS = 512_000
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,99}$")
# Spec keys that look like inline credentials are rejected with a pointer to secretRef.
_SECRETISH = re.compile(r"(secret|password|token|api_?key|header_value)", re.IGNORECASE)


@dataclass(frozen=True)
class Manifest:
	kind: str
	name: str
	spec: dict
	index: int = 0
	bundle: str | None = None

	def to_raw(self) -> dict:
		"""The manifest as a request object again (what saved plans and revisions store)."""
		metadata = {"name": self.name}
		if self.bundle:
			metadata["bundle"] = self.bundle
		return {"apiVersion": API_VERSION, "kind": self.kind, "metadata": metadata, "spec": self.spec}

	@property
	def key(self) -> tuple[str, str]:
		return (self.kind, self.name)

	@property
	def label(self) -> str:
		return f"{self.kind}/{self.name}"


@dataclass(frozen=True)
class FieldSpec:
	"""Type contract for one scalar spec field."""

	type: str  # "str" | "int" | "float" | "bool"
	choices: tuple[str, ...] = ()

	def check(self, label: str, key: str, value):
		where = f"{label}: spec.{key}"
		if self.type == "bool":
			if not isinstance(value, bool):
				raise ValidationError(f"{where} must be a boolean.")
		elif self.type == "int":
			if isinstance(value, bool) or not isinstance(value, int):
				raise ValidationError(f"{where} must be an integer.")
		elif self.type == "float":
			if isinstance(value, bool) or not isinstance(value, (int, float)):
				raise ValidationError(f"{where} must be a number.")
		else:
			if not isinstance(value, str):
				raise ValidationError(f"{where} must be a string.")
			if self.choices and value not in self.choices:
				raise ValidationError(f"{where} must be one of: {', '.join(self.choices)}.")
		return value


@dataclass(frozen=True)
class TableSpec:
	"""A child table exposed as a list of row objects under one spec key."""

	fieldname: str
	key: str  # row field that identifies the row (required, link)
	row_fields: dict[str, FieldSpec]
	ref_kind: str | None = None  # manifest kind the key refers to, if any
	defaults: dict = field(default_factory=dict)


def check_unknown_keys(label: str, where: str, given: dict, allowed) -> None:
	for key in given:
		if key in allowed:
			continue
		if _SECRETISH.search(str(key)):
			raise ValidationError(
				f"{label}: {where}.{key} looks like an inline credential. "
				"Credentials are never accepted inline; reference a site secret with a secretRef."
			)
		raise ValidationError(f"{label}: unknown field {where}.{key}.")


def validate_scalars(label: str, spec: dict, fields: dict[str, FieldSpec]) -> None:
	for key, fspec in fields.items():
		if key in spec:
			fspec.check(label, key, spec[key])


def validate_table(label: str, key: str, rows, table: TableSpec) -> None:
	where = f"{label}: spec.{key}"
	if not isinstance(rows, list):
		raise ValidationError(f"{where} must be a list.")
	seen = set()
	for i, row in enumerate(rows):
		if not isinstance(row, dict):
			raise ValidationError(f"{where}[{i}] must be an object.")
		check_unknown_keys(label, f"{key}[{i}]", row, table.row_fields)
		ident = row.get(table.key)
		if not ident or not isinstance(ident, str):
			raise ValidationError(f"{where}[{i}].{table.key} is required.")
		if ident in seen:
			raise ValidationError(f"{where} lists '{ident}' more than once.")
		seen.add(ident)
		for fkey, fspec in table.row_fields.items():
			if fkey in row:
				fspec.check(label, f"{key}[{i}].{fkey}", row[fkey])


def parse_manifest(raw, index: int = 0) -> Manifest:
	if not isinstance(raw, dict):
		raise ValidationError(f"Manifest #{index + 1} must be an object.")
	if raw.get("apiVersion") != API_VERSION:
		raise ValidationError(f"Manifest #{index + 1}: apiVersion must be '{API_VERSION}'.")
	kind = raw.get("kind")
	if not kind or not isinstance(kind, str):
		raise ValidationError(f"Manifest #{index + 1}: kind is required.")
	metadata = raw.get("metadata")
	name = metadata.get("name") if isinstance(metadata, dict) else None
	if not isinstance(name, str) or not NAME_RE.match(name):
		raise ValidationError(
			f"Manifest #{index + 1}: metadata.name is required (1-100 chars: letters, digits, space, . _ -)."
		)
	bundle = metadata.get("bundle")
	if bundle is not None:
		from huf.api.v1.config.options import check_bundle_name

		check_bundle_name(bundle, f"{kind}/{name}: metadata.bundle")
	spec = raw.get("spec", {})
	if spec is None:
		spec = {}
	if not isinstance(spec, dict):
		raise ValidationError(f"{kind}/{name}: spec must be an object.")
	extra = set(raw) - {"apiVersion", "kind", "metadata", "spec"}
	if extra:
		raise ValidationError(f"{kind}/{name}: unknown top-level field(s): {', '.join(sorted(extra))}.")
	return Manifest(kind=kind, name=name, spec=spec, index=index, bundle=bundle)


def _as_bool(value, default=False) -> bool:
	if value is None or value == "":
		return default
	if isinstance(value, str):
		return value.strip().lower() in ("1", "true", "yes", "on")
	return bool(value)


def _load_structured(text: str):
	try:
		return json.loads(text)
	except ValueError:
		pass
	try:
		docs = [d for d in yaml.safe_load_all(text) if d is not None]
	except yaml.YAMLError as exc:
		raise ValidationError(f"Manifest is neither valid JSON nor YAML: {str(exc).splitlines()[0]}") from exc
	return docs


def parse_request(form) -> tuple[list[Manifest], dict]:
	"""Parse a plan/apply request body into manifests plus options."""
	if form.get("yaml") is not None:
		text = form.get("yaml")
		if not isinstance(text, str):
			raise ValidationError("yaml must be a string.")
		if len(text) > MAX_PAYLOAD_CHARS:
			raise ValidationError("Manifest payload is too large.")
		raw = _load_structured(text)
	elif form.get("manifests") is not None:
		raw = form.get("manifests")
	elif form.get("manifest") is not None:
		raw = form.get("manifest")
	else:
		raise ValidationError("Provide 'manifests' (list), 'manifest' (object) or 'yaml' (string).")

	if isinstance(raw, str):
		if len(raw) > MAX_PAYLOAD_CHARS:
			raise ValidationError("Manifest payload is too large.")
		raw = _load_structured(raw)
	if isinstance(raw, dict):
		raw = [raw]
	if not isinstance(raw, list) or not raw:
		raise ValidationError("At least one manifest is required.")
	if len(raw) > MAX_MANIFESTS:
		raise ValidationError(f"At most {MAX_MANIFESTS} manifests per request.")

	manifests = [parse_manifest(item, i) for i, item in enumerate(raw)]
	seen = set()
	for m in manifests:
		if m.key in seen:
			raise ValidationError(f"{m.label} appears more than once.")
		seen.add(m.key)
	options = {
		"atomic": _as_bool(form.get("atomic")),
		"dry_run": _as_bool(form.get("dry_run")),
	}
	return manifests, options
