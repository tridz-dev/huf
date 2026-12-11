# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""SEP-2640 (skills extension) methods for ``/huf/api/v1/mcp``: ``skills/list``, ``skills/get``,
``resources/read``, ``resources/directory/read`` and ``resources/list``.

Legacy protocol versions only (2025-11-25, 2025-06-18), so results carry no ``ttlMs`` or ``cacheScope``.
Which skills exist for a caller is decided by ``huf.ai.skills.publishing.catalog.visible_skills`` on every
call. An invisible skill and an unknown one both answer ``-32602 "Unknown skill resource"``.
"""

from __future__ import annotations

import base64
import binascii
import json
from posixpath import basename, dirname

from huf.ai.external import audit
from huf.ai.external.capabilities import caller_client
from huf.ai.skills.publishing import catalog
from huf.ai.skills.publishing.catalog import UnknownSkillResource

SUPPORTED_VERSIONS = ("2025-11-25", "2025-06-18")
DEFAULT_VERSION = SUPPORTED_VERSIONS[0]
METHODS = frozenset(
	{"skills/list", "skills/get", "resources/read", "resources/directory/read", "resources/list"}
)
REQUIRED_SCOPES = ("mcp:read", "skills:read")
PAGE_SIZE = 50
INVALID_PARAMS, METHOD_NOT_FOUND, UNAUTHORIZED = -32602, -32601, -32001
UNKNOWN = "Unknown skill resource"


class SkillRpcError(Exception):
	def __init__(self, code: int, message: str):
		super().__init__(message)
		self.code, self.message = code, message


def negotiate_version(requested) -> str:
	return requested if isinstance(requested, str) and requested in SUPPORTED_VERSIONS else DEFAULT_VERSION


def capabilities(tools_on: bool) -> dict:
	"""``capabilities`` of the initialize result: tools when published capabilities are on, and the
	skills extension (with ``resources``, which the SEP requires alongside it) when skills are on."""
	result: dict = {"tools": {"listChanged": False}} if tools_on else {}
	if catalog.skills_enabled():
		result["resources"] = {}
		result["extensions"] = {catalog.SKILLS_EXTENSION: {"directoryRead": True}}
	return result


def _rpc_error(rpc_id, code: int, message: str) -> dict:
	return {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": code, "message": message}}


REFUSAL_REASONS = {
	"Invalid skill URI": "invalid_uri",
	"Expected a skill's SKILL.md URI": "not_skill_md",
	"Invalid pagination cursor": "bad_cursor",
	"Unknown skill directory": "unknown_directory",
	UNKNOWN: "unknown_or_invisible",
}
URI_LOG_CHARS = 200


def _deny(context, method: str, code: int, reason: str, params: dict) -> None:
	"""Audit one refused request: method, JSON-RPC code, a reason code and the requested URI cut short
	(a probe is worth seeing); never any skill content. Unlike the response, the reason tells a missing
	client apart from an unknown skill."""
	uri = params.get("uri") if isinstance(params, dict) else None
	audit.emit(
		"deny",
		context,
		method=method,
		code=code,
		reason=reason,
		uri=uri[:URI_LOG_CHARS] if isinstance(uri, str) else None,
	)


def reply(context, rpc_id, method: str, params: dict) -> dict:
	"""JSON-RPC response for one skills or resources method."""
	if not catalog.skills_enabled():
		_deny(context, method, METHOD_NOT_FOUND, "skills_disabled", params)
		return _rpc_error(rpc_id, METHOD_NOT_FOUND, "Method not found.")
	scopes = context.credential_scopes
	# ``None`` (a session-style or ``all`` OAuth credential) is unrestricted, as in invoke.require_run_scope.
	if scopes is not None and not all(scope in scopes for scope in REQUIRED_SCOPES):
		_deny(context, method, UNAUTHORIZED, "scope_missing", params)
		return _rpc_error(
			rpc_id, UNAUTHORIZED, "This credential lacks the 'mcp:read' and 'skills:read' scopes."
		)
	try:
		return {"jsonrpc": "2.0", "id": rpc_id, "result": HANDLERS[method](context, params)}
	except (SkillRpcError, UnknownSkillResource) as err:
		code = getattr(err, "code", INVALID_PARAMS)
		message = getattr(err, "message", str(err))
		reason = REFUSAL_REASONS.get(message, "refused")
		if reason == "unknown_or_invisible" and not caller_client(context):
			reason = "no_client"
		_deny(context, method, code, reason, params)
		return _rpc_error(rpc_id, code, message)


# ---------------------------------------------------------------------------- paging
def _encode_cursor(after: str, scope: str | None = None) -> str:
	payload: dict = {"v": 1, "after": after}
	if scope is not None:
		payload["dir"] = scope
	return base64.b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode("ascii")


def _after(cursor, scope: str | None = None) -> str | None:
	if cursor is None:
		return None
	try:
		payload = json.loads(base64.b64decode(cursor, validate=True).decode("utf-8"))
		if payload.get("v") != 1 or not isinstance(payload.get("after"), str) or payload.get("dir") != scope:
			raise ValueError
		return payload["after"]
	except (ValueError, TypeError, binascii.Error, AttributeError, RecursionError):
		raise SkillRpcError(INVALID_PARAMS, "Invalid pagination cursor") from None


def _slice(uris: list[str], cursor, scope: str | None = None) -> tuple[list[str], str | None]:
	"""One page of the sorted ``uris`` after the cursor, and the next cursor."""
	after = _after(cursor, scope)
	rest = [uri for uri in sorted(uris) if after is None or uri > after]
	page = rest[:PAGE_SIZE]
	return page, (_encode_cursor(page[-1], scope) if len(rest) > PAGE_SIZE else None)


# ---------------------------------------------------------------------------- methods
def _skills_list(context, params: dict) -> dict:
	by_uri = {skill.uri: skill for skill in catalog.visible_skills(context).values()}
	page, next_cursor = _slice(list(by_uri), params.get("cursor"))
	entries = [e for e in (catalog.entry(by_uri[uri]) for uri in page) if e is not None]
	audit.emit("skills_list", context, count=len(entries), uris=[e["uri"] for e in entries])
	result: dict = {"skills": entries}
	if next_cursor:
		result["nextCursor"] = next_cursor
	return result


def _visible(context, name: str):
	skill = catalog.visible_skills(context, only_name=name).get(name) if name else None
	if skill is None:
		raise SkillRpcError(INVALID_PARAMS, UNKNOWN)
	return skill


def _skills_get(context, params: dict) -> dict:
	name, rel = catalog.parse_uri(params.get("uri"))
	if rel != catalog.SKILL_MD:
		raise SkillRpcError(INVALID_PARAMS, "Expected a skill's SKILL.md URI")
	entry = catalog.entry(_visible(context, name))
	if entry is None:
		raise SkillRpcError(INVALID_PARAMS, UNKNOWN)
	audit.emit("skill_read", context, uri=entry["uri"], count=len(entry["resources"]))
	return {"skill": entry}


def _resources_read(context, params: dict) -> dict:
	name, rel = catalog.parse_uri(params.get("uri"))
	if not rel:
		raise SkillRpcError(INVALID_PARAMS, UNKNOWN)
	text = catalog.read_text(_visible(context, name), rel)
	audit.emit("skill_read", context, uri=params["uri"], size=len(text.encode("utf-8")))
	return {"contents": [{"uri": params["uri"], "mimeType": catalog.mime_type(rel), "text": text}]}


def _child(skill, path: str, is_dir: bool) -> dict:
	item = {"uri": catalog.resource_uri(skill.name, path), "name": basename(path)}
	if is_dir:
		item["mimeType"] = "inode/directory"
		return item
	item["mimeType"] = catalog.mime_type(path)
	if path == catalog.SKILL_MD:
		item.update(name=skill.frontmatter["name"], description=skill.frontmatter["description"])
	return item


def _directory_read(context, params: dict) -> dict:
	uri = params.get("uri")
	name, rel = catalog.parse_uri(uri)
	if not name:  # the namespace root lists the visible skill directories
		children = {
			catalog.resource_uri(skill.name): {
				"uri": catalog.resource_uri(skill.name),
				"name": skill.name,
				"mimeType": "inode/directory",
			}
			for skill in catalog.visible_skills(context).values()
		}
	else:
		skill = _visible(context, name)
		table = catalog.resource_table(skill)
		directories = {""}
		for path in table:
			parent = dirname(path)
			while parent:
				directories.add(parent)
				parent = dirname(parent)
		if not table or rel not in directories:
			raise SkillRpcError(INVALID_PARAMS, "Unknown skill directory")
		children = {}
		for path in table:
			if dirname(path) == rel:
				children[catalog.resource_uri(name, path)] = _child(skill, path, False)
		for path in directories - {""}:
			if dirname(path) == rel:
				children[catalog.resource_uri(name, path)] = _child(skill, path, True)
	page, next_cursor = _slice(list(children), params.get("cursor"), uri)
	audit.emit("skill_read", context, uri=uri, count=len(page))
	result: dict = {"resources": [children[item] for item in page]}
	if next_cursor:
		result["nextCursor"] = next_cursor
	return result


def _resources_list(_context, _params: dict) -> dict:
	return {"resources": []}  # like Frappe: skills are found through skills/list, not resources/list


HANDLERS = {
	"skills/list": _skills_list,
	"skills/get": _skills_get,
	"resources/read": _resources_read,
	"resources/directory/read": _directory_read,
	"resources/list": _resources_list,
}
