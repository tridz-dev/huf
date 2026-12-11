"""Pre-validate a gated create/update on a managed remote site before it is parked (RFS-087).

Reads the remote doctype schema (cached per binding for a short time) and checks that mandatory fields
without a default are present and that Link values exist, so a doomed call is returned to the model as a
normal tool error instead of becoming a confirmation the user approves in vain. If the schema cannot be
read the call fails OPEN (it is parked as before) with a note. Reads go through ``execute_mcp_tool``, i.e.
the same managed policy path as any other read.
"""

import json
import time

from huf.ai.remote_site import policy

SCHEMA_TTL_SECONDS = 120
MAX_LINK_CHECKS = 10
GATED_TOOLS = ("create_document", "update_document")
_NO_VALUE_TYPES = {
	"Section Break", "Column Break", "Tab Break", "HTML", "Button", "Heading", "Image", "Fold",
	"Table", "Table MultiSelect", "Check", "Geolocation", "Dynamic Link",
}
_cache = {}


def clear_cache():
	_cache.clear()


def _payload(result):
	"""The JSON payload of an MCP result, or None if it is an error or unreadable."""
	if not isinstance(result, dict) or result.get("error") or result.get("success") is False or result.get("isError"):
		return None
	payload = result.get("structuredContent")
	if not isinstance(payload, (dict, list)):
		payload = None
		for part in result.get("content") or []:
			if isinstance(part, dict) and part.get("type") == "text":
				try:
					payload = json.loads(part.get("text") or "")
				except ValueError:
					return None
				break
	if isinstance(payload, dict) and isinstance(payload.get("data"), (dict, list)):
		payload = payload["data"]
	return payload


def parse_schema_fields(result):
	"""List of field dicts from a get_doctype_schema result, or None when it has no field list."""
	payload = _payload(result)
	if isinstance(payload, dict):
		payload = payload.get("fields")
	if isinstance(payload, list) and payload and all(isinstance(f, dict) for f in payload):
		return payload
	return None


def _blank(value):
	return value is None or (isinstance(value, str) and not value.strip())


def find_problems(fields, data, is_create):
	"""``(problems, link_checks)``: mandatory-field messages and ``(fieldname, target_doctype, value)`` to verify."""
	problems, links = [], []
	data = data if isinstance(data, dict) else {}
	for f in fields:
		name, ftype = f.get("fieldname"), f.get("fieldtype")
		if not name or ftype in _NO_VALUE_TYPES or name == "naming_series":
			continue
		if is_create and f.get("reqd") and _blank(f.get("default")) and not f.get("read_only") \
				and not f.get("depends_on") and not f.get("mandatory_depends_on") and _blank(data.get(name)):
			problems.append(f"{name} is required")
		value = data.get(name)
		if ftype == "Link" and f.get("options") and isinstance(value, str) and value.strip():
			links.append((name, f["options"], value))
	return problems, links


def _count(result):
	payload = _payload(result)
	if isinstance(payload, dict):
		payload = next((payload[k] for k in ("count", "total", "result") if k in payload), None)
	if isinstance(payload, bool) or not isinstance(payload, (int, float)):
		return None
	return int(payload)


async def prevalidate(
	agent_doc, server_name, tool_name, arguments, fingerprint, execute=None, now=time.monotonic, allowed_doctypes=""
):
	"""Returns ``(error, note)``: ``error`` is a message for the model (do not park), ``note`` a fail-open remark."""
	if tool_name not in GATED_TOOLS or not isinstance(arguments, dict):
		return None, None
	doctype = arguments.get("doctype")
	if not isinstance(doctype, str) or not doctype:
		return None, None
	if execute is None:
		from huf.ai.mcp_client import execute_mcp_tool as execute

	key = (server_name, fingerprint, doctype)
	hit = _cache.get(key)
	fields = hit[1] if hit and now() - hit[0] < SCHEMA_TTL_SECONDS else None
	if fields is None:
		try:
			schema = await execute(server_name, "get_doctype_schema", {"doctype": doctype}, agent=agent_doc)
			fields = parse_schema_fields(schema)
		except Exception:
			fields = None
		if fields is None:
			return None, "Argument pre-check skipped: the doctype schema could not be read."
		_cache[key] = (now(), fields)

	problems, links = find_problems(fields, arguments.get("data"), tool_name == "create_document")
	unchecked = 0
	for fieldname, target, value in links[:MAX_LINK_CHECKS]:
		if not policy.doctype_allowed(target, allowed_doctypes):
			# RFS-090: the count read would be refused by the binding, so the value cannot be verified: refuse it.
			problems.append(
				f'{fieldname} "{value}" links to {target}, which is outside this binding\'s allowed doctypes, '
				"so it cannot be verified; leave the field out or use a doctype the binding allows"
			)
			continue
		try:
			res = await execute(
				server_name, "count_documents", {"doctype": target, "filters": {"name": value}}, agent=agent_doc
			)
			count = _count(res)
		except Exception:
			count = None
		if count is None:
			unchecked += 1
		elif count == 0:
			problems.append(f'{fieldname} "{value}" not found in {target}')
	unchecked += max(0, len(links) - MAX_LINK_CHECKS)
	if problems:
		return "; ".join(problems) + ". Fix the arguments (call get_doctype_schema first) and try again.", None
	if unchecked:
		return None, "Argument pre-check skipped for some link values (could not be verified)."
	return None, None
