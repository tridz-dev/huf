# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""MCP SDK glue and the two primitive session operations (list and read resources)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from huf.ai.mcp_support.resource_types import (
	MAX_LIST_PAGES,
	MAX_LISTED_RESOURCES,
	SKILLS_EXTENSION_ID,
	NotTextResource,
	ResourceTooLarge,
	SizeMismatch,
	SkillDiscoveryError,
	_int_or_none,
)

# --------------------------------------------------------------------------- SDK glue


def _request_types():
	"""Build the custom ``skills/list`` and ``skills/get`` request and result models.

	Done lazily (and cached) so importing this module never needs a working ``mcp`` install.
	"""
	global _REQ
	if _REQ is not None:
		return _REQ
	from typing import Literal

	import mcp.types as types

	class SkillsListRequest(types.Request[dict[str, Any] | None, Literal["skills/list"]]):
		method: Literal["skills/list"] = "skills/list"
		params: dict[str, Any] | None = None

	class SkillsGetRequest(types.Request[dict[str, Any] | None, Literal["skills/get"]]):
		method: Literal["skills/get"] = "skills/get"
		params: dict[str, Any] | None = None

	class SkillsListResult(BaseModel):
		model_config = ConfigDict(extra="allow", populate_by_name=True)
		skills: list[Any] = Field(default_factory=list)
		next_cursor: str | None = Field(default=None, alias="nextCursor")

	class SkillsGetResult(BaseModel):
		model_config = ConfigDict(extra="allow", populate_by_name=True)
		skill: Any = None

	_REQ = (SkillsListRequest, SkillsGetRequest, SkillsListResult, SkillsGetResult)
	return _REQ


_REQ: tuple | None = None


def _protocol_errors() -> tuple[type[BaseException], ...]:
	"""The SDK's JSON-RPC error type: ``McpError`` on mcp<2, ``MCPError`` on mcp>=2."""
	found: list[type[BaseException]] = [ValueError]  # pydantic.ValidationError is a ValueError
	try:
		from mcp.shared import exceptions as mcp_exceptions
	except Exception:  # noqa: BLE001
		return tuple(found)
	for attr in ("MCPError", "McpError"):
		cls = getattr(mcp_exceptions, attr, None)
		if isinstance(cls, type):
			found.append(cls)
	return tuple(found)


def _as_dict(obj: Any) -> dict:
	if isinstance(obj, dict):
		return obj
	dump = getattr(obj, "model_dump", None)
	if callable(dump):
		# by_alias keeps camelCase keys (mimeType, nextCursor) under mcp>=2 too.
		return dump(by_alias=True, mode="json")
	return dict(getattr(obj, "__dict__", {}))


def _server_declares_skills(session: Any) -> bool:
	caps = getattr(session, "server_capabilities", None)  # mcp>=2
	if caps is None and callable(getattr(session, "get_server_capabilities", None)):
		caps = session.get_server_capabilities()  # mcp<2 public accessor
	if caps is None:
		caps = getattr(session, "_server_capabilities", None)  # last resort on older mcp<2
	if caps is None:
		return False
	extensions = _as_dict(caps).get("extensions")
	return isinstance(extensions, dict) and SKILLS_EXTENSION_ID in extensions


# --------------------------------------------------------------------------- session operations


async def _list_resources_op(session: Any) -> list[dict]:
	from mcp import types

	out: list[dict] = []
	seen_cursors: set[str] = set()
	cursor: str | None = None
	for _page in range(MAX_LIST_PAGES):
		if cursor is None:
			result = await session.list_resources()
		else:
			try:
				result = await session.list_resources(params=types.PaginatedRequestParams(cursor=cursor))
			except TypeError:  # old mcp<2 releases take the cursor positionally
				result = await session.list_resources(cursor)
		data = _as_dict(result)
		for item in data.get("resources") or []:
			row = _as_dict(item)
			uri = str(row.get("uri") or "")
			if not uri:
				continue
			size = _int_or_none(row.get("size"))
			if size is None:
				size = _int_or_none((row.get("_meta") or row.get("meta") or {}).get("size"))
			out.append(
				{
					"uri": uri,
					"name": row.get("name"),
					"title": row.get("title"),
					"description": row.get("description"),
					"mime_type": row.get("mimeType") or row.get("mime_type"),
					"size": size,
				}
			)
			if len(out) > MAX_LISTED_RESOURCES:
				raise SkillDiscoveryError(f"The server lists more than {MAX_LISTED_RESOURCES} resources.")
		cursor = data.get("nextCursor") or data.get("next_cursor")
		if not cursor:
			return out
		if cursor in seen_cursors:
			raise SkillDiscoveryError("The server repeated a pagination cursor.")
		seen_cursors.add(cursor)
	raise SkillDiscoveryError(f"The server returned more than {MAX_LIST_PAGES} pages of resources.")


async def _read_text_op(session: Any, uri: str, max_bytes: int, expected_size: int | None = None) -> str:
	"""Read one text resource. ``expected_size`` is the byte length the skills entry declared; a read
	of any other length is a verification failure, the same as a digest mismatch (SEP-2640)."""
	result = await session.read_resource(uri)
	contents = _as_dict(result).get("contents") or []
	rows = [_as_dict(c) for c in contents]
	if not rows:
		raise SkillDiscoveryError(f"The server returned no content for {uri}.")
	row = next((r for r in rows if str(r.get("uri")) == uri), rows[0])
	text = row.get("text")
	if not isinstance(text, str):
		raise NotTextResource(f"{uri} is not a text resource.")
	size = len(text.encode("utf-8"))
	if expected_size is not None and size != expected_size:
		raise SizeMismatch(f"{uri} is {size} bytes, but the server declared {expected_size}.")
	if size > max_bytes:
		raise ResourceTooLarge(f"{uri} is {size} bytes; the limit is {max_bytes}.")
	return text
