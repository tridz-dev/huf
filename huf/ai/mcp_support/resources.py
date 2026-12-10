# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Read resources and discover skills on a remote MCP server (read-only).

Huf's MCP client is tools-only. This module adds the resource side that "skills over MCP" needs:
list and read resources, and find the skills a server publishes. Every call goes through
``execute_with_mcp_session`` (OAuth refresh, 429/5xx backoff), always for the one server document
the caller passes in, so a skill from server A can never cause a read on server B. Nothing here
fetches a URL itself: a URI is only ever handed to that one server's ``resources/read``.

Everything a server returns is untrusted input (see ``MCP_UNTRUSTED_NOTE``). This module only
parses and bounds it; it never executes it and never stores it.

Discovery tries three shapes in order and reports which one produced each entry
(``SkillEntry.discovery_mode``):

1. ``sep2640``: the server declares the ``io.modelcontextprotocol/skills`` extension (SEP-2640)
   and answers ``skills/list`` (paginated). Entries carry verbatim frontmatter and a complete
   file list with sha256 digests and sizes.
2. ``index``: ``skill://index.json`` (the discovery 0.2.0 shape, which the Figma server serves
   today). It names the skills but has no digests and no file list, so the files are found by
   URI prefix in ``resources/list``.
3. ``resources``: a ``resources/list`` scan for ``skill://<path>/SKILL.md``. Works with any
   resource-only server.

SDK verification (recorded 2026-12-10, against mcp 1.30.0 and mcp 2.3.0, both exercised by
``test_mcp_skill_discovery.py`` and the fixture server):

* ``skills/list`` and ``skills/get`` are not SDK methods in either version, but both versions let
  ``ClientSession.send_request`` carry a custom request: a ``types.Request`` subclass with a
  literal ``method`` works on mcp<2 and mcp>=2 (mcp>=2 also reads ``type(request).name_param``,
  which a subclass inherits).
* The *result* model must declare its fields. mcp>=2 validates ``Result`` subclasses without
  ``extra="allow"`` semantics, so ``skills`` and ``nextCursor`` were silently dropped when the
  result type was ``types.Result``. A plain pydantic model with explicit fields works on both.
* Server capabilities: ``session.server_capabilities`` on mcp>=2; on mcp<2 only the private
  ``session._server_capabilities`` exists. Both expose ``extensions`` (a dict) once dumped.
* ``mcp_client._open_mcp_session`` does not declare the skills extension in the *client*
  capabilities (``ClientSession(extensions=...)`` exists only on mcp>=2). SEP-2640 does not make
  that a precondition for ``skills/list``, so servers are expected to answer anyway. If one
  rejects the call, ``skills/list`` fails with a protocol error and discovery falls through to the
  index and ``resources/list`` shapes. Declaring the extension would need an edit to
  ``mcp_client.py``, which is out of scope here.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from huf.ai.mcp_client import MCP_UNTRUSTED_NOTE, execute_with_mcp_session
from huf.ai.skills.validation import MAX_SKILL_BYTES, MAX_SKILL_FILES

__all__ = [
	"MCP_UNTRUSTED_NOTE",  # re-exported: callers label anything read here with it
	"NotTextResource",
	"ResourceTooLarge",
	"SkillDiscoveryError",
	"SkillEntry",
	"SkillFile",
	"SkillNotFound",
	"discover_skills",
	"get_skill",
	"list_resources",
	"read_text_resource",
]

SKILLS_EXTENSION_ID = "io.modelcontextprotocol/skills"
SKILL_FILE_NAME = "SKILL.md"
INDEX_URI = "skill://index.json"

# Discovery modes, as stored on ``SkillEntry.discovery_mode``.
MODE_SEP2640 = "sep2640"
MODE_INDEX = "index"
MODE_RESOURCES = "resources"

# Per-file read cap, as Frappe Flow's load_skill uses.
DEFAULT_MAX_FILE_BYTES = 256 * 1024
MAX_INDEX_BYTES = 1024 * 1024
# Bounds on what a hostile or buggy server can make us hold or loop over.
MAX_LIST_PAGES = 100
MAX_LISTED_RESOURCES = 10_000
MAX_SKILL_ENTRIES = 500
MAX_URI_LENGTH = 2048

DYNAMIC_RESOURCES = "dynamic"
_DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_SCHEME_RE = re.compile(r"^([A-Za-z][A-Za-z0-9+.\-]*)://(.*)$", re.DOTALL)
_ENCODED_SEPARATOR_RE = re.compile(r"%(2e|2f|5c)", re.IGNORECASE)
_CONTROL_RE = re.compile(r"[\x00-\x20\x7f\\?#]")


class SkillDiscoveryError(Exception):
	"""A resource or skill request failed for a reason worth showing to the admin."""


class SkillNotFound(SkillDiscoveryError):
	"""The server does not serve a skill at the requested URI."""


class ResourceTooLarge(SkillDiscoveryError):
	"""A resource is bigger than the cap the caller asked for."""


class NotTextResource(SkillDiscoveryError):
	"""A resource came back as binary content (``blob``) or with no text."""


@dataclass
class SkillFile:
	uri: str
	rel_path: str
	size: int | None = None
	digest: str | None = None
	mime_type: str | None = None

	def as_dict(self) -> dict:
		return {
			"uri": self.uri,
			"rel_path": self.rel_path,
			"size": self.size,
			"digest": self.digest,
			"mime_type": self.mime_type,
		}


@dataclass
class SkillEntry:
	"""One skill a server publishes, whichever shape it was found in.

	``unsupported_reason`` is set (and ``supported`` is False) for an entry Huf will not import in
	v1: more than 512 files, more than 16 MiB declared, ``"dynamic"`` resources, or a malformed
	entry. Such entries stay in the result so the UI can say why.
	"""

	uri: str
	skill_path: str
	name: str
	description: str | None
	frontmatter: dict | None
	files: list[SkillFile]
	discovery_mode: str
	warnings: list[str] = field(default_factory=list)
	unsupported_reason: str | None = None

	@property
	def supported(self) -> bool:
		return self.unsupported_reason is None

	@property
	def declared_bytes(self) -> int:
		return sum(f.size or 0 for f in self.files)

	def as_dict(self) -> dict:
		return {
			"uri": self.uri,
			"skill_path": self.skill_path,
			"name": self.name,
			"description": self.description,
			"frontmatter": self.frontmatter,
			"files": [f.as_dict() for f in self.files],
			"discovery_mode": self.discovery_mode,
			"warnings": list(self.warnings),
			"unsupported_reason": self.unsupported_reason,
		}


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
	if caps is None:
		caps = getattr(session, "_server_capabilities", None)  # mcp<2 has no public accessor
	if caps is None:
		return False
	extensions = _as_dict(caps).get("extensions")
	return isinstance(extensions, dict) and SKILLS_EXTENSION_ID in extensions


# --------------------------------------------------------------------------- URI helpers


def _split_uri(uri: Any) -> tuple[str, str] | None:
	"""(scheme, rest) for a well-formed URI string, else None. Rejects traversal and controls."""
	if not isinstance(uri, str) or not uri or len(uri) > MAX_URI_LENGTH:
		return None
	match = _SCHEME_RE.match(uri)
	if not match:
		return None
	scheme, rest = match.group(1).lower(), match.group(2)
	if not rest or _CONTROL_RE.search(rest) or _ENCODED_SEPARATOR_RE.search(rest):
		return None
	if any(seg in ("", ".", "..") for seg in rest.split("/")):
		return None
	return scheme, rest


def _check_uri(uri: Any) -> str:
	if _split_uri(uri) is None:
		raise SkillDiscoveryError(f"Not a usable resource URI: {str(uri)[:200]!r}")
	return uri


def _skill_path_from_uri(uri: Any) -> tuple[str, str] | None:
	"""(scheme, skill_path) when ``uri`` is ``<scheme>://<skill-path>/SKILL.md``."""
	split = _split_uri(uri)
	if split is None:
		return None
	scheme, rest = split
	suffix = "/" + SKILL_FILE_NAME
	if not rest.endswith(suffix) or len(rest) == len(suffix):
		return None
	return scheme, rest[: -len(suffix)]


def _prefix(uri: str, skill_path: str) -> str:
	scheme = _split_uri(uri)[0]  # type: ignore[index]
	# The scheme is case-insensitive; keep the spelling the server used.
	return f"{uri.split('://', 1)[0]}://{skill_path}/" if scheme else ""


def _int_or_none(value: Any) -> int | None:
	if isinstance(value, bool):
		return None
	if isinstance(value, int) and value >= 0:
		return value
	return None


def _apply_caps(entry: SkillEntry) -> SkillEntry:
	if entry.unsupported_reason:
		return entry
	if len(entry.files) > MAX_SKILL_FILES:
		entry.unsupported_reason = f"The skill has {len(entry.files)} files; the limit is {MAX_SKILL_FILES}."
	elif entry.declared_bytes > MAX_SKILL_BYTES:
		entry.unsupported_reason = (
			f"The skill declares {entry.declared_bytes} bytes; the limit is {MAX_SKILL_BYTES}."
		)
	return entry


def _unsupported(uri: str, skill_path: str, name: str, mode: str, reason: str, **kw) -> SkillEntry:
	return SkillEntry(
		uri=uri,
		skill_path=skill_path,
		name=name,
		description=kw.get("description"),
		frontmatter=kw.get("frontmatter"),
		files=[],
		discovery_mode=mode,
		unsupported_reason=reason,
	)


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


async def _read_text_op(session: Any, uri: str, max_bytes: int) -> str:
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
	if size > max_bytes:
		raise ResourceTooLarge(f"{uri} is {size} bytes; the limit is {max_bytes}.")
	return text


def _build_sep_entry(raw: Any) -> SkillEntry | None:
	"""Normalize one ``skills/list`` or ``skills/get`` entry. None when it has no usable URI."""
	if not isinstance(raw, dict):
		return None
	uri = raw.get("uri")
	parsed = _skill_path_from_uri(uri)
	if parsed is None:
		return None
	_scheme, skill_path = parsed
	frontmatter = raw.get("frontmatter")
	last_segment = skill_path.rsplit("/", 1)[-1]
	if not isinstance(frontmatter, dict):
		return _unsupported(
			uri, skill_path, last_segment, MODE_SEP2640, "The entry has no frontmatter object."
		)
	name = frontmatter.get("name") if isinstance(frontmatter.get("name"), str) else last_segment
	description = frontmatter.get("description") if isinstance(frontmatter.get("description"), str) else None

	def bad(reason: str) -> SkillEntry:
		return _unsupported(
			uri,
			skill_path,
			name,
			MODE_SEP2640,
			reason,
			description=description,
			frontmatter=frontmatter,
		)

	resources = raw.get("resources")
	if resources == DYNAMIC_RESOURCES:
		return bad(
			'The server generates this skill dynamically (resources: "dynamic"), so it has no '
			"digests to verify or approve. Huf does not import dynamic skills."
		)
	if not isinstance(resources, list):
		return bad("The entry has no resources list.")
	if len(resources) > MAX_SKILL_FILES:
		return bad(f"The skill has {len(resources)} files; the limit is {MAX_SKILL_FILES}.")

	prefix = _prefix(uri, skill_path)
	files: list[SkillFile] = []
	seen: set[str] = set()
	for res in resources:
		res = res if isinstance(res, dict) else {}
		file_uri = res.get("uri")
		size = _int_or_none(res.get("size"))
		digest = res.get("digest")
		if _split_uri(file_uri) is None or not str(file_uri).startswith(prefix):
			return bad(f"A file ({str(file_uri)[:120]!r}) is outside the skill directory.")
		if file_uri in seen:
			return bad(f"The file {file_uri} is listed twice.")
		if size is None or not isinstance(digest, str) or not _DIGEST_RE.match(digest):
			return bad(f"The file {file_uri} has no valid size and sha256 digest.")
		seen.add(file_uri)
		files.append(SkillFile(file_uri, file_uri[len(prefix) :], size, digest, res.get("mimeType")))
	if uri not in seen:
		return bad("The resources list does not include SKILL.md itself.")

	entry = SkillEntry(
		uri=uri,
		skill_path=skill_path,
		name=name,
		description=description,
		frontmatter=frontmatter,
		files=files,
		discovery_mode=MODE_SEP2640,
	)
	if name != last_segment:
		entry.warnings.append(f"The skill name {name!r} differs from the last URI segment {last_segment!r}.")
	return _apply_caps(entry)


async def _sep_list_op(session: Any) -> list[SkillEntry]:
	list_request, _get_request, list_result, _get_result = _request_types()
	entries: list[SkillEntry] = []
	seen_cursors: set[str] = set()
	cursor: str | None = None
	for _page in range(MAX_LIST_PAGES):
		params = {"cursor": cursor} if cursor else {}
		result = await session.send_request(list_request(params=params), list_result)
		for raw in result.skills:
			entry = _build_sep_entry(raw)
			if entry is not None:
				entries.append(entry)
			if len(entries) > MAX_SKILL_ENTRIES:
				raise SkillDiscoveryError(f"The server lists more than {MAX_SKILL_ENTRIES} skills.")
		cursor = result.next_cursor
		if not cursor:
			return entries
		if cursor in seen_cursors:
			raise SkillDiscoveryError("The server repeated a pagination cursor.")
		seen_cursors.add(cursor)
	raise SkillDiscoveryError(f"The server returned more than {MAX_LIST_PAGES} pages of skills.")


def _group_files(skill_uris: dict[str, str], resources: list[dict]) -> dict[str, list[SkillFile]]:
	"""Assign each ``skill://`` resource to the skill whose directory is its longest prefix.

	``skill_uris`` maps skill_path -> SKILL.md URI. A nested skill (``a/b`` inside ``a``) owns
	its own files; the enclosing skill does not list them.
	"""
	paths = sorted(skill_uris, key=len, reverse=True)
	files: dict[str, dict[str, SkillFile]] = {p: {} for p in paths}
	for res in resources:
		uri = res["uri"]
		if _split_uri(uri) is None or uri == INDEX_URI:
			continue
		for path in paths:
			prefix = f"{skill_uris[path].rsplit('/', 1)[0]}/"
			if uri.startswith(prefix):
				files[path].setdefault(
					uri, SkillFile(uri, uri[len(prefix) :], res.get("size"), None, res.get("mime_type"))
				)
				break
	result: dict[str, list[SkillFile]] = {}
	for path, bucket in files.items():
		skill_md = skill_uris[path]
		if skill_md not in bucket:  # keep SKILL.md in every file list, even when not listed
			bucket[skill_md] = SkillFile(skill_md, SKILL_FILE_NAME, None, None, None)
		result[path] = sorted(bucket.values(), key=lambda f: (f.rel_path != SKILL_FILE_NAME, f.rel_path))
	return result


def _resolve_index_url(url: Any) -> str | None:
	if not isinstance(url, str):
		return None
	url = url.strip()
	if "://" not in url:  # relative to the index: skill://<path>/SKILL.md
		url = "skill://" + url.lstrip("/")
	return url if _skill_path_from_uri(url) and url.startswith("skill://") else None


async def _index_op(session: Any, resources: list[dict]) -> list[SkillEntry]:
	text = await _read_text_op(session, INDEX_URI, MAX_INDEX_BYTES)
	try:
		index = json.loads(text)
	except ValueError as exc:
		raise SkillDiscoveryError(f"{INDEX_URI} is not valid JSON.") from exc
	rows = index.get("skills") if isinstance(index, dict) else None
	if not isinstance(rows, list):
		raise SkillDiscoveryError(f"{INDEX_URI} has no skills list.")
	found: dict[str, dict] = {}
	for row in rows:
		if not isinstance(row, dict) or row.get("type") != "skill-md":
			continue
		uri = _resolve_index_url(row.get("url"))
		if uri:
			found.setdefault(_skill_path_from_uri(uri)[1], {"uri": uri, "row": row})  # type: ignore[index]
	if len(found) > MAX_SKILL_ENTRIES:
		raise SkillDiscoveryError(f"The server lists more than {MAX_SKILL_ENTRIES} skills.")
	grouped = _group_files({p: v["uri"] for p, v in found.items()}, resources)
	entries = []
	for path, info in found.items():
		row = info["row"]
		name = row.get("name") if isinstance(row.get("name"), str) else path.rsplit("/", 1)[-1]
		description = row.get("description") if isinstance(row.get("description"), str) else None
		entry = SkillEntry(
			uri=info["uri"],
			skill_path=path,
			name=name,
			description=description,
			frontmatter=None,
			files=grouped[path],
			discovery_mode=MODE_INDEX,
		)
		entries.append(_apply_caps(entry))
	return entries


def _scan_entries(resources: list[dict]) -> list[SkillEntry]:
	found: dict[str, dict] = {}
	for res in resources:
		uri = res["uri"]
		parsed = _skill_path_from_uri(uri)
		if parsed and parsed[0] == "skill" and uri == f"skill://{parsed[1]}/{SKILL_FILE_NAME}":
			found.setdefault(parsed[1], res)
	if len(found) > MAX_SKILL_ENTRIES:
		raise SkillDiscoveryError(f"The server lists more than {MAX_SKILL_ENTRIES} skills.")
	grouped = _group_files({p: r["uri"] for p, r in found.items()}, resources)
	entries = []
	for path, res in found.items():
		entry = SkillEntry(
			uri=res["uri"],
			skill_path=path,
			name=path.rsplit("/", 1)[-1],
			description=res.get("description"),
			frontmatter=None,
			files=grouped[path],
			discovery_mode=MODE_RESOURCES,
		)
		entries.append(_apply_caps(entry))
	return entries


async def _discover_op(session: Any) -> list[SkillEntry]:
	protocol_errors = _protocol_errors()

	# (i) SEP-2640. An empty or failing listing is not proof the server has no skills.
	if _server_declares_skills(session):
		try:
			entries = await _sep_list_op(session)
		except protocol_errors:
			entries = []
		if entries:
			return entries

	try:
		resources = await _list_resources_op(session)
	except protocol_errors:
		resources = []  # no resources capability: nothing to find in (ii) or (iii)

	# (ii) skill://index.json
	try:
		entries = await _index_op(session, resources)
	except (SkillDiscoveryError, *protocol_errors):
		entries = []
	if entries:
		return entries

	# (iii) resources/list scan
	return _scan_entries(resources)


async def _get_skill_op(session: Any, uri: str) -> SkillEntry:
	protocol_errors = _protocol_errors()
	if _server_declares_skills(session):
		_list_request, get_request, _list_result, get_result = _request_types()
		try:
			result = await session.send_request(get_request(params={"uri": uri}), get_result)
			entry = _build_sep_entry(result.skill)
			if entry is not None and entry.uri == uri:
				return entry
		except protocol_errors:
			pass  # unknown to skills/get, or not implemented: try the other shapes
	for entry in await _discover_op(session):
		if entry.uri == uri:
			return entry
	raise SkillNotFound(f"The server does not serve a skill at {uri}.")


# --------------------------------------------------------------------------- public API


def _run(coro):
	"""Run a coroutine from sync code (whitelisted API methods are sync)."""
	try:
		asyncio.get_running_loop()
	except RuntimeError:
		return asyncio.run(coro)
	import concurrent.futures

	with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
		return pool.submit(asyncio.run, coro).result()


async def _call(server_doc, operation):
	"""Run ``operation(session)`` on this server and re-raise our own errors with their type.

	``execute_with_mcp_session`` logs and re-wraps every exception as a plain ``Exception``, which
	would turn "not found" or "too large" into error-log noise. So the operation hands its own
	``SkillDiscoveryError`` back as a value and it is raised here, outside the session.
	"""

	async def guarded(session):
		try:
			return await operation(session)
		except SkillDiscoveryError as exc:
			return _Failed(exc)

	outcome = await execute_with_mcp_session(server_doc, guarded)
	if isinstance(outcome, _Failed):
		raise outcome.error
	return outcome


@dataclass
class _Failed:
	error: SkillDiscoveryError


async def list_resources_async(server_doc) -> list[dict]:
	"""Every resource the server lists (all pages), as dicts with uri, name, title, description,
	mime_type and size (``size`` or ``_meta.size``; None when unknown)."""
	return await _call(server_doc, _list_resources_op)


async def read_text_resource_async(server_doc, uri: str, max_bytes: int = DEFAULT_MAX_FILE_BYTES) -> str:
	"""The text of one resource on this server. Binary content and anything over ``max_bytes``
	raise ``NotTextResource`` / ``ResourceTooLarge``; the content is never truncated."""
	_check_uri(uri)
	if not isinstance(max_bytes, int) or isinstance(max_bytes, bool) or max_bytes <= 0:
		raise SkillDiscoveryError("max_bytes must be a positive integer.")

	async def operation(session):
		return await _read_text_op(session, uri, max_bytes)

	return await _call(server_doc, operation)


async def discover_skills_async(server_doc) -> list[SkillEntry]:
	"""The skills this server publishes. See the module docstring for the three shapes."""
	return await _call(server_doc, _discover_op)


async def get_skill_async(server_doc, uri: str) -> SkillEntry:
	"""One skill by its SKILL.md URI: ``skills/get`` when the extension is declared (and the
	server knows the URI), else found through the other shapes. Raises ``SkillNotFound``."""
	_check_uri(uri)

	async def operation(session):
		return await _get_skill_op(session, uri)

	return await _call(server_doc, operation)


def list_resources(server_doc) -> list[dict]:
	return _run(list_resources_async(server_doc))


def read_text_resource(server_doc, uri: str, max_bytes: int = DEFAULT_MAX_FILE_BYTES) -> str:
	return _run(read_text_resource_async(server_doc, uri, max_bytes))


def discover_skills(server_doc) -> list[SkillEntry]:
	return _run(discover_skills_async(server_doc))


def get_skill(server_doc, uri: str) -> SkillEntry:
	return _run(get_skill_async(server_doc, uri))


def sha256_digest(data: bytes | str) -> str:
	"""``sha256:<hex>`` of the raw bytes, the form SEP-2640 digests use."""
	raw = data.encode("utf-8") if isinstance(data, str) else data
	return "sha256:" + hashlib.sha256(raw).hexdigest()
