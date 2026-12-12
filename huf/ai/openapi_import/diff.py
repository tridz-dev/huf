"""Breaking-change detection for OpenAPI re-imports (T08-PR6).

Pure Python, no Frappe imports, no network. Compares the stored import snapshot (the list of
``api._signature`` dicts written by the last successful commit) with the signatures of a freshly
fetched spec. Snapshots written before PR6 lack the newer keys (``param_schemas``,
``body_contract``, ``response_required``); checks that need a missing key are skipped, so old
snapshots never produce false breaking changes.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass

SEVERITY_BREAKING = "breaking"
SEVERITY_WARNING = "warning"
SEVERITY_INFO = "info"

_KIND_RANK = {"read": 0, "write": 1, "destructive": 2}

_SEVERITY_BY_CATEGORY = {
	"operation_removed": SEVERITY_BREAKING,
	"method_or_path_changed": SEVERITY_BREAKING,
	"classification_escalated": SEVERITY_BREAKING,
	"security_changed": SEVERITY_BREAKING,
	"param_removed": SEVERITY_BREAKING,
	"required_param_added": SEVERITY_BREAKING,
	"param_now_required": SEVERITY_BREAKING,
	"param_type_changed": SEVERITY_BREAKING,
	"param_enum_narrowed": SEVERITY_BREAKING,
	"body_removed": SEVERITY_BREAKING,
	"body_added_required": SEVERITY_BREAKING,
	"body_content_type_changed": SEVERITY_BREAKING,
	"body_now_required": SEVERITY_BREAKING,
	"required_body_field_added": SEVERITY_BREAKING,
	"response_required_field_removed": SEVERITY_BREAKING,
	"deprecated": SEVERITY_WARNING,
	"param_type_widened": SEVERITY_WARNING,
	"operation_added": SEVERITY_INFO,
	"classification_relaxed": SEVERITY_INFO,
	"param_added": SEVERITY_INFO,
	"body_added_optional": SEVERITY_INFO,
}

# (old type, new type) pairs that accept every old value, so they are not breaking.
_WIDENINGS = frozenset({("integer", "number")})


@dataclass(frozen=True)
class Change:
	operation_id: str
	category: str
	severity: str
	detail: str

	def to_dict(self) -> dict:
		return asdict(self)


def _change(op_id: str, category: str, detail: str) -> Change:
	return Change(op_id, category, _SEVERITY_BY_CATEGORY[category], detail)


def _canon(value) -> str:
	return json.dumps(value, sort_keys=True, default=str)


def _index(snapshot) -> dict:
	if not isinstance(snapshot, list):
		return {}
	return {s["operation_id"]: s for s in snapshot if isinstance(s, dict) and s.get("operation_id")}


def _params(sig: dict) -> dict:
	"""``{"in:name": required}`` from the ``params`` list ("in:name" with a trailing ``*`` when required)."""
	out = {}
	for raw in sig.get("params") or []:
		required = raw.endswith("*")
		out[raw[:-1] if required else raw] = required
	return out


def _compare_schema(op_id: str, key: str, old: dict, new: dict) -> list[Change]:
	out = []
	old_type, new_type = old.get("type"), new.get("type")
	if old_type and new_type and old_type != new_type:
		if (old_type, new_type) in _WIDENINGS:
			out.append(_change(op_id, "param_type_widened", f"{key}: {old_type} -> {new_type}"))
		else:
			out.append(_change(op_id, "param_type_changed", f"{key}: {old_type} -> {new_type}"))
	old_enum, new_enum = old.get("enum"), new.get("enum")
	if new_enum is not None:
		removed = set(old_enum or []) - set(new_enum)
		if old_enum is None or removed:
			out.append(_change(op_id, "param_enum_narrowed", f"{key}: enum restricted"))
	return out


def _compare_params(op_id: str, old: dict, new: dict) -> list[Change]:
	o, n = _params(old), _params(new)
	out = []
	for key in sorted(o.keys() - n.keys()):
		out.append(_change(op_id, "param_removed", key))
	for key in sorted(n.keys() - o.keys()):
		if n[key]:
			out.append(_change(op_id, "required_param_added", key))
		else:
			out.append(_change(op_id, "param_added", key))
	for key in sorted(o.keys() & n.keys()):
		if n[key] and not o[key]:
			out.append(_change(op_id, "param_now_required", key))
	old_schemas, new_schemas = old.get("param_schemas"), new.get("param_schemas")
	if isinstance(old_schemas, dict) and isinstance(new_schemas, dict):
		for key in sorted(old_schemas.keys() & new_schemas.keys()):
			out.extend(_compare_schema(op_id, key, old_schemas[key] or {}, new_schemas[key] or {}))
	return out


def _compare_body(op_id: str, old: dict, new: dict) -> list[Change]:
	if "body_contract" not in old or "body_contract" not in new:
		return []
	ob, nb = old["body_contract"], new["body_contract"]
	if ob is None and nb is None:
		return []
	if ob is None:
		if nb.get("required"):
			return [_change(op_id, "body_added_required", "request body")]
		return [_change(op_id, "body_added_optional", "request body")]
	if nb is None:
		return [_change(op_id, "body_removed", "request body")]
	out = []
	old_ct, new_ct = old.get("body"), new.get("body")
	if old_ct and new_ct and old_ct != new_ct:
		out.append(_change(op_id, "body_content_type_changed", f"{old_ct} -> {new_ct}"))
	if nb.get("required") and not ob.get("required"):
		out.append(_change(op_id, "body_now_required", "request body"))
	for field_name in sorted(set(nb.get("fields") or []) - set(ob.get("fields") or [])):
		out.append(_change(op_id, "required_body_field_added", field_name))
	return out


def _compare_response(op_id: str, old: dict, new: dict) -> list[Change]:
	if "response_required" not in old or "response_required" not in new:
		return []
	gone = sorted(set(old["response_required"] or []) - set(new["response_required"] or []))
	return [_change(op_id, "response_required_field_removed", field_name) for field_name in gone]


def _compare_operation(op_id: str, old: dict, new: dict) -> list[Change]:
	out = []
	if old.get("method") != new.get("method") or old.get("path") != new.get("path"):
		detail = f"{old.get('method')} {old.get('path')} -> {new.get('method')} {new.get('path')}"
		out.append(_change(op_id, "method_or_path_changed", detail))
	old_kind, new_kind = old.get("kind"), new.get("kind")
	if old_kind in _KIND_RANK and new_kind in _KIND_RANK and old_kind != new_kind:
		if _KIND_RANK[new_kind] > _KIND_RANK[old_kind]:
			out.append(_change(op_id, "classification_escalated", f"{old_kind} -> {new_kind}"))
		else:
			out.append(_change(op_id, "classification_relaxed", f"{old_kind} -> {new_kind}"))
	if new.get("deprecated") and not old.get("deprecated"):
		out.append(_change(op_id, "deprecated", "operation marked deprecated"))
	if "security" in old and "security" in new and _canon(old["security"]) != _canon(new["security"]):
		out.append(_change(op_id, "security_changed", "security requirements differ"))
	out.extend(_compare_params(op_id, old, new))
	out.extend(_compare_body(op_id, old, new))
	out.extend(_compare_response(op_id, old, new))
	return out


def diff_snapshots(old, new) -> list[Change]:
	"""Changes from the stored snapshot ``old`` to the freshly built signatures ``new``.

	Empty or missing ``old`` (first import, legacy import) yields no changes.
	"""
	old_idx, new_idx = _index(old), _index(new)
	if not old_idx:
		return []
	out = [_change(op_id, "operation_removed", op_id) for op_id in sorted(old_idx.keys() - new_idx.keys())]
	out += [_change(op_id, "operation_added", op_id) for op_id in sorted(new_idx.keys() - old_idx.keys())]
	for op_id in sorted(old_idx.keys() & new_idx.keys()):
		out.extend(_compare_operation(op_id, old_idx[op_id], new_idx[op_id]))
	return out


def has_breaking(changes) -> bool:
	return any(c.severity == SEVERITY_BREAKING for c in changes)


def breaking_operation_ids(changes) -> set:
	return {c.operation_id for c in changes if c.severity == SEVERITY_BREAKING}
