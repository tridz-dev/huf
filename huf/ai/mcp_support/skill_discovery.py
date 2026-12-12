# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Find the skills a server publishes: SEP-2640 ``skills/list``, ``skill://index.json``, or a scan."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from huf.ai.mcp_support.failure_hints import describe_rpc_error
from huf.ai.mcp_support.resource_io import (
	_list_resources_op,
	_protocol_errors,
	_read_text_op,
	_request_types,
	_server_declares_skills,
)
from huf.ai.mcp_support.resource_types import (
	_DIGEST_RE,
	DYNAMIC_RESOURCES,
	INDEX_URI,
	MAX_INDEX_BYTES,
	MAX_LIST_PAGES,
	MAX_SKILL_ENTRIES,
	MODE_INDEX,
	MODE_RESOURCES,
	MODE_SEP2640,
	SKILL_FILE_NAME,
	SkillDiscoveryError,
	SkillEntry,
	SkillFile,
	SkillNotFound,
	SkillsGetFailed,
	_apply_caps,
	_decode_rel_path,
	_int_or_none,
	_prefix,
	_skill_path_from_uri,
	_split_uri,
	_unsupported,
)
from huf.ai.skills.validation import MAX_SKILL_FILES


def _build_sep_entry(raw: Any) -> SkillEntry | None:
	"""Normalize one ``skills/list`` or ``skills/get`` entry. None when it has no usable URI."""
	if not isinstance(raw, dict):
		return None
	uri = raw.get("uri")
	parsed = _skill_path_from_uri(uri)
	if parsed is None:
		return None
	scheme, skill_path = parsed
	if scheme != "skill":  # SEP-2640 skills live under skill://, as the index and scan modes require
		return None
	frontmatter = raw.get("frontmatter")
	last_segment = skill_path.rsplit("/", 1)[-1]
	if not isinstance(frontmatter, dict):
		return _unsupported(
			uri, skill_path, last_segment, MODE_SEP2640, "The entry has no frontmatter object."
		)
	raw_name = frontmatter.get("name")
	name = raw_name if isinstance(raw_name, str) else last_segment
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

	# SEP-2640: the final segment of the entry's URI MUST equal frontmatter.name.
	if not isinstance(raw_name, str):
		return bad("The frontmatter has no name.")
	if raw_name != last_segment:
		return bad(
			f"The frontmatter name {raw_name!r} differs from the last URI segment {last_segment!r}, "
			"which SEP-2640 forbids."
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
	seen_paths: set[str] = set()
	for res in resources:
		res = res if isinstance(res, dict) else {}
		file_uri = res.get("uri")
		size = _int_or_none(res.get("size"))
		digest = res.get("digest")
		if _split_uri(file_uri, allow_markup=True) is None or not str(file_uri).startswith(prefix):
			return bad(f"A file ({str(file_uri)[:120]!r}) is outside the skill directory.")
		if file_uri in seen:
			return bad(f"The file {file_uri} is listed twice.")
		if size is None or not isinstance(digest, str) or not _DIGEST_RE.match(digest):
			return bad(f"The file {file_uri} has no valid size and sha256 digest.")
		rel_path = _decode_rel_path(file_uri[len(prefix) :])
		if rel_path is None:
			return bad(f"The file {file_uri} has a path that is not valid UTF-8 once decoded.")
		if rel_path in seen_paths:
			return bad(f"Two files decode to the same path {rel_path!r}.")
		seen.add(file_uri)
		seen_paths.add(rel_path)
		files.append(SkillFile(file_uri, rel_path, size, digest, res.get("mimeType")))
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


def _group_files(
	skill_uris: dict[str, str], resources: list[dict]
) -> tuple[dict[str, list[SkillFile]], dict[str, str]]:
	"""Assign each ``skill://`` resource to the skill whose directory is its longest prefix.

	``skill_uris`` maps skill_path -> SKILL.md URI. A nested skill (``a/b`` inside ``a``) owns
	its own files; the enclosing skill does not list them. Returns the files per skill and, for a
	skill the SEP shape would refuse too, the reason: a path that is not UTF-8 once decoded, or two
	files that decode to one path.
	"""
	paths = sorted(skill_uris, key=len, reverse=True)
	problems: dict[str, str] = {}
	files: dict[str, dict[str, SkillFile]] = {p: {} for p in paths}
	for res in resources:
		uri = res["uri"]
		if _split_uri(uri, allow_markup=True) is None or uri == INDEX_URI:
			continue
		for path in paths:
			prefix = f"{skill_uris[path].rsplit('/', 1)[0]}/"
			if uri.startswith(prefix):
				rel = _decode_rel_path(uri[len(prefix) :])
				if rel is None:
					problems.setdefault(
						path, f"The file {uri} has a path that is not valid UTF-8 once decoded."
					)
					break
				if uri not in files[path]:
					if any(f.rel_path == rel for f in files[path].values()):
						problems.setdefault(path, f"Two files decode to the same path {rel!r}.")
					files[path][uri] = SkillFile(uri, rel, res.get("size"), None, res.get("mime_type"))
				break
	result: dict[str, list[SkillFile]] = {}
	for path, bucket in files.items():
		skill_md = skill_uris[path]
		if skill_md not in bucket:  # keep SKILL.md in every file list, even when not listed
			bucket[skill_md] = SkillFile(skill_md, SKILL_FILE_NAME, None, None, None)
		result[path] = sorted(bucket.values(), key=lambda f: (f.rel_path != SKILL_FILE_NAME, f.rel_path))
	return result, problems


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
	grouped, problems = _group_files({p: v["uri"] for p, v in found.items()}, resources)
	entries = []
	for path, info in found.items():
		row = info["row"]
		name = row.get("name") if isinstance(row.get("name"), str) else path.rsplit("/", 1)[-1]
		description = row.get("description") if isinstance(row.get("description"), str) else None
		if path in problems:
			entries.append(
				_unsupported(info["uri"], path, name, MODE_INDEX, problems[path], description=description)
			)
			continue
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
	grouped, problems = _group_files({p: r["uri"] for p, r in found.items()}, resources)
	entries = []
	for path, res in found.items():
		if path in problems:
			name = path.rsplit("/", 1)[-1]
			entries.append(
				_unsupported(
					res["uri"], path, name, MODE_RESOURCES, problems[path], description=res.get("description")
				)
			)
			continue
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
	sep_error: Exception | None = None
	if _server_declares_skills(session):
		try:
			entries = await _sep_list_op(session)
		except protocol_errors as exc:
			entries, sep_error = [], exc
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
	entries = _scan_entries(resources)
	if not entries and sep_error is not None:
		# The server says it publishes skills, skills/list failed, and no other shape found any:
		# an empty answer here would hide the failure from the admin.
		reason = describe_rpc_error(sep_error) or sep_error
		raise SkillDiscoveryError(
			f"The server declares the skills extension, but skills/list failed: {reason}"
		) from sep_error
	return entries


async def _get_skill_op(session: Any, uri: str, use_get: bool = True) -> SkillEntry:
	"""One skill by URI: ``skills/get`` when declared (and ``use_get``), else the discovery walk.

	``SkillsGetFailed`` means ``skills/get`` broke the session rather than answering. The caller opens
	a new session and calls again with ``use_get=False``.
	"""
	protocol_errors = _protocol_errors()
	if use_get and _server_declares_skills(session):
		_list_request, get_request, _list_result, get_result = _request_types()
		try:
			result = await session.send_request(get_request(params={"uri": uri}), get_result)
			entry = _build_sep_entry(result.skill)
			if entry is not None and entry.uri == uri:
				return entry
		except protocol_errors:
			pass  # unknown to skills/get, or not implemented: try the other shapes
		except (asyncio.TimeoutError, TimeoutError):
			raise
		except Exception as exc:
			raise SkillsGetFailed(f"skills/get failed: {exc}") from exc
	for entry in await _discover_op(session):
		if entry.uri == uri:
			return entry
	raise SkillNotFound(f"The server does not serve a skill at {uri}.")
