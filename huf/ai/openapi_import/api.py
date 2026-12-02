"""Admin API for OpenAPI import (T08-PR5): ``preview``, ``commit`` and ``test_operation``.

Every endpoint first checks the ``huf_openapi_import_enabled`` site flag, then requires System Manager
or the ``tools.manage`` capability. ``preview`` writes nothing. ``commit`` creates/updates
``HTTP Operation`` tools idempotently (keyed ``source_app="openapi:<import>"``, ``source_file=<operation_id>``)
and re-uses the seed "preserve admin edits, only tighten security" rule. ``test_operation`` runs one tool
through the PR2 runtime with a 10 s timeout and a redacted response.
"""

from __future__ import annotations

import hashlib
import json
import re
from urllib.parse import urlparse

import frappe
from frappe import _

from huf.ai.openapi_import.classify import KINDS, classify
from huf.ai.openapi_import.diff import breaking_operation_ids, diff_snapshots, has_breaking
from huf.ai.openapi_import.normalize import OperationSpec, normalize_spec
from huf.ai.openapi_import.parser import MAX_SPEC_BYTES, OpenAPIImportError, load_spec
from huf.ai.tools.types import openapi_safety_fields

FLAG = "huf_openapi_import_enabled"
ALLOW_HTTP_FLAG = "huf_openapi_import_allow_http"
CAPABILITY = "tools.manage"
TEST_TIMEOUT_SECONDS = 10
SOURCE_PREFIX = "openapi:"
TOOL_TYPE_LINK = "Integrations"
MAX_SERVICE_LEN = 40
MAX_DESCRIPTION_CHARS = 1000
SOURCE_TYPES = ("URL", "Upload", "Paste")
_PROTECTED_HEADERS = frozenset({
	"authorization", "proxy-authorization", "x-api-key", "x-auth-token", "authorization-signature",
	"cookie", "host", "content-length", "content-type", "transfer-encoding", "connection", "upgrade",
})
_ARG_BAD_CHARS = re.compile(r"[^A-Za-z0-9_-]+")
_PATH_VAR_OK = re.compile(r"^[A-Za-z0-9_.-]+$")
_PATH_VAR_RE = re.compile(r"\{([^{}]*)\}")


# --------------------------------------------------------------------------- guards


def _guard() -> None:
	"""Flag first, then role/capability. Raises PermissionError."""
	if not frappe.conf.get(FLAG):
		frappe.throw(_("OpenAPI import is disabled on this site."), frappe.PermissionError)
	user = frappe.session.user
	if user == "Guest":
		frappe.throw(_("Login required."), frappe.PermissionError)
	from huf.permissions import has_capability

	if "System Manager" in frappe.get_roles(user) or has_capability(user, CAPABILITY):
		return
	frappe.throw(_("You are not permitted to import OpenAPI specs."), frappe.PermissionError)


def _as_dict(value, label: str) -> dict:
	if value in (None, "", []):
		return {}
	if isinstance(value, str):
		try:
			value = json.loads(value)
		except ValueError:
			frappe.throw(_("{0} must be a JSON object").format(label))
	if not isinstance(value, dict):
		frappe.throw(_("{0} must be a JSON object").format(label))
	return value


def _as_list(value, label: str) -> list:
	if value in (None, ""):
		return []
	if isinstance(value, str):
		try:
			value = json.loads(value)
		except ValueError:
			value = [v.strip() for v in value.split(",") if v.strip()]
	if not isinstance(value, list):
		frappe.throw(_("{0} must be a list").format(label))
	return [str(v) for v in value]


def _check_base_url(url: str) -> str:
	url = (url or "").strip()
	parsed = urlparse(url)
	if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
		frappe.throw(_("Base URL must be an http(s) URL with a host and no credentials"))
	if parsed.scheme == "http" and not frappe.conf.get(ALLOW_HTTP_FLAG):
		frappe.throw(_("Plain http:// is not allowed; use https:// (or enable {0})").format(ALLOW_HTTP_FLAG))
	if parsed.query or parsed.fragment:
		frappe.throw(_("Base URL must not contain a query or fragment"))
	return url.rstrip("/")


# --------------------------------------------------------------------------- spec loading


def _read_source(source_type: str, spec_text, source_url) -> bytes:
	if source_type not in SOURCE_TYPES:
		frappe.throw(_("source_type must be one of {0}").format(", ".join(SOURCE_TYPES)))
	if source_type == "URL":
		url = (source_url or "").strip()
		parsed = urlparse(url)
		if parsed.scheme not in ("http", "https") or not parsed.hostname:
			frappe.throw(_("A valid source URL is required"))
		if parsed.scheme == "http" and not frappe.conf.get(ALLOW_HTTP_FLAG):
			frappe.throw(_("Spec URLs must use https://"))
		from huf.ai.http_handler import fetch_limited_bytes

		try:
			return fetch_limited_bytes(url, MAX_SPEC_BYTES, timeout=15)
		except ValueError as e:
			frappe.throw(str(e))
	if isinstance(spec_text, dict):
		spec_text = json.dumps(spec_text)
	if not isinstance(spec_text, (str, bytes)) or not spec_text:
		frappe.throw(_("The spec content is empty"))
	raw = spec_text.encode("utf-8") if isinstance(spec_text, str) else bytes(spec_text)
	if len(raw) > MAX_SPEC_BYTES:
		frappe.throw(_("Spec is larger than the allowed size"))
	return raw


def _parse(raw: bytes) -> tuple[dict, list[OperationSpec]]:
	try:
		doc = load_spec(raw)
		return doc, normalize_spec(doc)
	except OpenAPIImportError as e:
		frappe.throw(_("Invalid OpenAPI spec: {0}").format(str(e)))


# --------------------------------------------------------------------------- operation -> tool


def _slug(text: str, limit: int) -> str:
	return (re.sub(r"[^a-zA-Z0-9]+", "_", text or "").strip("_").lower() or "api")[:limit]


def _unsupported_reasons(op: OperationSpec) -> list:
	reasons = list(op.unsupported)
	for p in op.params:
		if p["in"] == "cookie":
			reasons.append(f"cookie parameter {p['name']}")
		elif p["in"] == "header" and p["name"].lower() in _PROTECTED_HEADERS:
			reasons.append(f"reserved header {p['name']}")
		elif p["in"] == "path" and not _PATH_VAR_OK.match(p["name"]):
			reasons.append(f"path parameter {p['name']}")
	template_vars = _PATH_VAR_RE.findall(op.path)
	declared = {p["name"] for p in op.params if p["in"] == "path"}
	if any(v not in declared for v in template_vars):
		reasons.append("path variable without a declared parameter")
	if any(c in op.path for c in "?#\\ ") or "//" in op.path or any(s in (".", "..") for s in op.path.split("/")):
		reasons.append("unsupported path template")
	return reasons


def _build_definition(op: OperationSpec) -> dict:
	"""HTTP Operation ``http_operation_def`` (no secrets) for a supported operation."""
	props, required, mapping = {}, [], {}
	used: set = set()

	def claim(name: str, suffix: str) -> str:
		base = _ARG_BAD_CHARS.sub("_", name).strip("_") or "arg"
		arg, n = base[:64], 2
		if arg in used:
			arg = f"{base[: 64 - len(suffix) - 1]}_{suffix}"
		while arg in used:
			arg = f"{base[:55]}_{suffix}{n}"
			n += 1
		used.add(arg)
		return arg

	ordered = sorted(op.params, key=lambda p: 0 if p["in"] == "path" else 1)
	for p in ordered:
		if p["in"] == "path":
			arg = p["name"]  # must equal the template variable
			used.add(arg)
		else:
			arg = claim(p["name"], p["in"])
		schema = dict(p.get("schema") or {"type": "string"})
		if p.get("description") and not schema.get("description"):
			schema["description"] = p["description"][:500]
		props[arg] = schema
		spec = {"in": p["in"]}
		if arg != p["name"]:
			spec["name"] = p["name"]
		mapping[arg] = spec
		if p.get("required"):
			required.append(arg)

	definition = {"input_schema": {"type": "object", "properties": props}, "parameters": mapping}
	if op.request_body:
		body_arg = claim("body", "body")
		props[body_arg] = op.request_body.get("schema") or {"type": "object"}
		if op.request_body.get("required"):
			required.append(body_arg)
		definition["body"] = {"content_type": op.request_body["content_type"], "arg": body_arg}
	if required:
		definition["input_schema"]["required"] = required
	return definition


def _tool_data(op: OperationSpec, kind: str, *, tool_name: str, base_url: str, auth_profile, import_name: str) -> dict:
	text = " - ".join(t for t in (op.summary, op.description) if t) or f"{op.method} {op.path}"
	data = {
		"tool_name": tool_name,
		"description": text[:MAX_DESCRIPTION_CHARS],
		"tool_type": TOOL_TYPE_LINK,
		"types": "HTTP Operation",
		"http_method": op.method,
		"http_path_template": op.path,
		"http_operation_def": json.dumps(_build_definition(op), sort_keys=True),
		"base_url": base_url,
		"auth_profile": auth_profile or None,
		"allowed_for_guest": 0,
		"source_app": f"{SOURCE_PREFIX}{import_name}",
		"source_file": op.operation_id,
		**openapi_safety_fields(kind),
	}
	return data


def _schema_digest(schema) -> dict:
	schema = schema if isinstance(schema, dict) else {}
	typ, enum = schema.get("type"), schema.get("enum")
	return {
		"type": typ if isinstance(typ, str) else None,
		"enum": sorted(json.dumps(v, sort_keys=True) for v in enum) if isinstance(enum, list) else None,
	}


def _required_keys(schema) -> list:
	if isinstance(schema, dict) and isinstance(schema.get("required"), list):
		return sorted(str(k) for k in schema["required"])
	return []


def _body_contract(body) -> dict | None:
	if not body:
		return None
	return {"required": bool(body.get("required")), "fields": _required_keys(body.get("schema"))}


def _signature(op: OperationSpec, kind: str) -> dict:
	# Keys used by diff.py (param_schemas, body_contract, response_required) are read tolerantly:
	# snapshots written before T08-PR6 lack them and the diff skips those checks.
	return {
		"operation_id": op.operation_id,
		"method": op.method,
		"path": op.path,
		"kind": kind,
		"params": sorted(f"{p['in']}:{p['name']}{'*' if p.get('required') else ''}" for p in op.params),
		"param_schemas": {f"{p['in']}:{p['name']}": _schema_digest(p.get("schema")) for p in op.params},
		"body": (op.request_body or {}).get("content_type"),
		"body_contract": _body_contract(op.request_body),
		"response_required": _required_keys(op.response_schema),
		"security": op.security,
		"deprecated": op.deprecated,
	}


def _load_snapshot(raw) -> list:
	if not raw:
		return []
	try:
		data = json.loads(raw)
	except ValueError:
		return []
	return data if isinstance(data, list) else []


def _update_gate(import_name, ops: list[OperationSpec], risk: dict, acknowledge: bool) -> tuple[list, bool]:
	"""Diff the stored snapshot against the new spec. Returns (changes, blocked).

	Blocked means breaking changes exist and were not acknowledged: the caller must not touch tools.
	"""
	if not import_name or not frappe.db.exists("OpenAPI Import", import_name):
		return [], False
	old = _load_snapshot(frappe.db.get_value("OpenAPI Import", import_name, "snapshot"))
	new = [_signature(op, risk[op.operation_id]["kind"]) for op in ops]
	changes = diff_snapshots(old, new)
	return changes, has_breaking(changes) and not acknowledge


def _affected_agents(import_name, changes) -> list:
	"""Tools created by the import for operations with breaking changes, and the agents that use them."""
	broken = breaking_operation_ids(changes)
	if not broken:
		return []
	rows = frappe.get_doc("OpenAPI Import", import_name).created_tools
	tools = [r.tool for r in rows if r.operation_id in broken and r.tool]
	if not tools:
		return []
	agents = {}
	for link in frappe.get_all("Agent Tool", filters={"tool": ["in", tools]}, fields=["tool", "parent"]):
		agents.setdefault(link.tool, set()).add(link.parent)
	return [{"tool": t, "agents": sorted(agents.get(t, set()))} for t in tools]


def _classify_all(ops: list[OperationSpec], overrides: dict) -> dict:
	out = {}
	for op in ops:
		override = overrides.get(op.operation_id)
		out[op.operation_id] = classify(op.to_dict(), risk_override=override, interactive=True)
	return out


def _clean_overrides(raw, warnings: list) -> dict:
	clean = {}
	for op_id, kind in _as_dict(raw, "overrides").items():
		if kind in KINDS:
			clean[str(op_id)] = kind
		else:
			warnings.append(f"Ignored invalid risk override for {op_id}")
	return clean


def _spec_warnings(doc: dict, ops: list[OperationSpec]) -> list:
	warnings = []
	if not ops:
		warnings.append("The spec has no operations")
	for op in ops:
		if op.deprecated:
			warnings.append(f"{op.operation_id}: deprecated")
	return warnings


# --------------------------------------------------------------------------- endpoints


@frappe.whitelist(methods=["POST"])
def preview(source_type: str = "Paste", spec_text=None, source_url=None, overrides=None):
	"""Parse and classify a spec. Writes nothing."""
	_guard()
	raw = _read_source(source_type, spec_text, source_url)
	doc, ops = _parse(raw)
	warnings = _spec_warnings(doc, ops)
	risk = _classify_all(ops, _clean_overrides(overrides, warnings))
	servers = []
	for op in ops:
		for s in op.servers:
			if s not in servers:
				servers.append(s)
	info = doc.get("info") if isinstance(doc.get("info"), dict) else {}
	return {
		"spec_hash": hashlib.sha256(raw).hexdigest(),
		"spec_version": str(info.get("version") or ""),
		"title": str(info.get("title") or ""),
		"servers": servers,
		"operations": [
			{
				**{k: v for k, v in op.to_dict().items() if k in ("operation_id", "method", "path", "summary", "tags", "deprecated")},
				"classification": risk[op.operation_id]["kind"],
				"reasons": risk[op.operation_id]["reasons"],
				"unsupported": _unsupported_reasons(op),
			}
			for op in ops
		],
		"warnings": warnings,
	}


def _resolve_auth_profile(auth_profile, base_url: str):
	if not auth_profile:
		return None
	if not frappe.db.exists("HTTP Auth Profile", auth_profile):
		frappe.throw(_("HTTP Auth Profile {0} not found").format(auth_profile))
	profile = frappe.get_doc("HTTP Auth Profile", auth_profile)
	from huf.ai.outbound.ssrf import extract_origin
	from huf.huf.doctype.http_auth_profile.auth_resolver import profile_allowed_for

	if not profile_allowed_for(profile, frappe.session.user):
		frappe.throw(_("You may not use this HTTP Auth Profile"), frappe.PermissionError)
	if extract_origin(profile.base_url_origin) != extract_origin(base_url):
		frappe.throw(_("The auth profile is bound to {0}, which differs from the selected base URL").format(profile.base_url_origin))
	return profile.name


def _import_doc(import_name, title, source_type, source_url, service, base_url, auth_profile):
	if import_name:
		if not frappe.db.exists("OpenAPI Import", import_name):
			frappe.throw(_("OpenAPI Import {0} not found").format(import_name))
		doc = frappe.get_doc("OpenAPI Import", import_name)
		doc.base_url, doc.auth_profile = base_url, auth_profile
		return doc
	service = _slug(service or title, MAX_SERVICE_LEN)
	return frappe.get_doc({
		"doctype": "OpenAPI Import", "title": (title or service)[:140], "source_type": source_type,
		"source_url": source_url if source_type == "URL" else None, "service": service,
		"base_url": base_url, "auth_profile": auth_profile, "status": "Draft",
	}).insert(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def commit(
	selected_operation_ids,
	base_url,
	source_type: str = "Paste",
	spec_text=None,
	source_url=None,
	import_name=None,
	title=None,
	service=None,
	auth_profile=None,
	overrides=None,
	expected_spec_hash=None,
	acknowledge_breaking=0,
):
	"""Create or update the selected operations as HTTP Operation tools (idempotent per import).

	If the re-import has breaking changes against the stored snapshot and ``acknowledge_breaking`` is
	not set, nothing is written except ``status="Update Pending"``; the response lists the changes and
	the agents affected.
	"""
	_guard()
	from huf.ai.app_seeding.loaders import _apply_seed_preserving_edits

	base_url = _check_base_url(base_url)
	selected = _as_list(selected_operation_ids, "selected_operation_ids")
	if not selected:
		frappe.throw(_("Select at least one operation"))
	raw = _read_source(source_type, spec_text, source_url)
	spec_hash = hashlib.sha256(raw).hexdigest()
	if expected_spec_hash and expected_spec_hash != spec_hash:
		frappe.throw(_("The spec changed since it was previewed; preview it again before importing"))
	spec_doc, ops = _parse(raw)
	by_id = {op.operation_id: op for op in ops}
	if unknown := [s for s in selected if s not in by_id]:
		frappe.throw(_("Unknown operation(s): {0}").format(", ".join(unknown[:10])))

	warnings = _spec_warnings(spec_doc, ops)
	risk = _classify_all(ops, _clean_overrides(overrides, warnings))
	changes, blocked = _update_gate(import_name, ops, risk, frappe.utils.cint(acknowledge_breaking))
	if blocked:
		frappe.db.set_value("OpenAPI Import", import_name, "status", "Update Pending")
		return {
			"import": import_name, "status": "Update Pending", "spec_hash": spec_hash, "tools": [], "skipped": [],
			"warnings": warnings, "breaking_changes": [c.to_dict() for c in changes],
			"affected": _affected_agents(import_name, changes),
		}
	profile = _resolve_auth_profile(auth_profile, base_url)
	info = spec_doc.get("info") if isinstance(spec_doc.get("info"), dict) else {}

	imp = _import_doc(import_name, title or str(info.get("title") or ""), source_type, source_url, service, base_url, profile)
	prefix = f"{_slug(imp.service, MAX_SERVICE_LEN)}__"
	owner_tag = f"{SOURCE_PREFIX}{imp.name}"

	plan, skipped = [], []
	for op_id in dict.fromkeys(selected):
		op = by_id[op_id]
		if reasons := _unsupported_reasons(op):
			skipped.append({"operation_id": op_id, "reason": "; ".join(reasons)})
			continue
		name = f"{prefix}{op_id}"[:128]
		existing_source = frappe.db.get_value("Agent Tool Function", name, "source_app") if frappe.db.exists("Agent Tool Function", name) else None
		if frappe.db.exists("Agent Tool Function", name) and existing_source != owner_tag:
			frappe.throw(_("A tool named {0} already exists and is not managed by this import").format(name))
		plan.append((op, name))

	results, rows = [], {r.operation_id: r for r in imp.created_tools}
	for op, name in plan:
		kind = risk[op.operation_id]["kind"]
		data = _tool_data(op, kind, tool_name=name, base_url=base_url, auth_profile=profile, import_name=imp.name)
		existed = frappe.db.exists("Agent Tool Function", name)
		tool = frappe.get_doc("Agent Tool Function", name) if existed else frappe.new_doc("Agent Tool Function")
		tool_warnings = _apply_seed_preserving_edits(tool, data)
		tool.tool_name = name
		tool.save(ignore_permissions=True) if existed else tool.insert(ignore_permissions=True)
		warnings.extend(tool_warnings)
		row = rows.get(op.operation_id) or imp.append("created_tools", {"operation_id": op.operation_id})
		row.tool, row.selected, row.risk_kind = tool.name, 1, kind
		results.append({"operation_id": op.operation_id, "tool": tool.name, "kind": kind, "created": not existed})

	for op_id, row in rows.items():
		if op_id not in {o.operation_id for o, _n in plan}:
			row.selected = 0
	imp.spec_hash = spec_hash
	imp.spec_version = str(info.get("version") or "")
	imp.snapshot = json.dumps([_signature(op, risk[op.operation_id]["kind"]) for op in ops], sort_keys=True)
	imp.status = "Imported"
	imp.save(ignore_permissions=True)
	return {
		"import": imp.name, "status": "Imported", "spec_hash": spec_hash, "tools": results, "skipped": skipped,
		"warnings": warnings, "breaking_changes": [c.to_dict() for c in changes],
	}


@frappe.whitelist(methods=["POST"])
def test_operation(tool, sample_args=None, confirm=0):
	"""Run one imported tool once (10 s timeout, redacted). Non-read tools need ``confirm``."""
	_guard()
	from huf.ai.http_handler import _run_http_request
	from huf.ai.tools import http_operation as ho
	from huf.huf.doctype.http_auth_profile.auth_resolver import build_profile_auth, redact

	if not frappe.db.exists("Agent Tool Function", tool):
		frappe.throw(_("Tool {0} not found").format(tool))
	tool_doc = frappe.get_doc("Agent Tool Function", tool)
	if tool_doc.types != ho.TOOL_TYPE or not str(tool_doc.source_app or "").startswith(SOURCE_PREFIX):
		frappe.throw(_("Only tools created by an OpenAPI import can be tested here"))
	if not tool_doc.is_read_only and not frappe.utils.cint(confirm):
		return {
			"success": False, "denied": True, "requires_confirmation": True,
			"error": "This operation can change data; resend with confirm=1 to run it once.",
		}
	args = _as_dict(sample_args, "sample_args")
	try:
		request = ho.build_request(tool_doc, args)
		definition = ho.parse_definition(tool_doc.http_operation_def)
	except ho.HTTPOperationError as e:
		return {"success": False, "error": str(e)}
	raw = _run_http_request(
		request["method"], request["url"], request["headers"], request["params"],
		request["data"], request["json_data"], tool_doc.name, timeout=TEST_TIMEOUT_SECONDS,
	)
	result = ho.shape_response(raw, definition)

	secrets = []
	if tool_doc.auth_profile:
		try:
			secrets += list(build_profile_auth(frappe.get_doc("HTTP Auth Profile", tool_doc.auth_profile)).secrets)
		except Exception:
			frappe.logger("huf").debug("openapi test: profile secrets unavailable", exc_info=True)
	for h in tool_doc.http_headers or []:
		secrets.append(h.get_password("value", raise_exception=False))
	return json.loads(redact(json.dumps(result, default=str), secrets))
