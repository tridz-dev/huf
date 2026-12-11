# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Shared types, limits and URI helpers for reading skills over MCP (see ``resources``)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote

from huf.ai.skills.validation import MAX_SKILL_BYTES, MAX_SKILL_FILES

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
# Frappe's sanitiser rewrites these in stored text (``a<b>`` gains a ``</b>``), so a URI holding them
# could not be matched against the one the server published.
_MARKUP_RE = re.compile(r"[<>\"']")


class SkillDiscoveryError(Exception):
	"""A resource or skill request failed for a reason worth showing to the admin."""


class SkillNotFound(SkillDiscoveryError):
	"""The server does not serve a skill at the requested URI."""


class ResourceTooLarge(SkillDiscoveryError):
	"""A resource is bigger than the cap the caller asked for."""


class NotTextResource(SkillDiscoveryError):
	"""A resource came back as binary content (``blob``) or with no text."""


class SessionLost(SkillDiscoveryError):
	"""A request ended the MCP session without a readable answer.

	mcp<2 does not read the body of an HTTP 400, which is how Frappe answers ``-32602`` for a URI it does
	not serve (and any other JSON-RPC error), so the session just dies. A caller that has another way to
	ask may open a new session and try it.
	"""


class SkillsGetFailed(SessionLost):
	"""``skills/get`` itself broke the session; ask again with ``skills/list``."""


class SizeMismatch(SkillDiscoveryError):
	"""A read returned a different number of bytes than the entry declared (SEP-2640 verification failure)."""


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


# --------------------------------------------------------------------------- URI helpers


def _split_uri(uri: Any, *, allow_markup: bool = False) -> tuple[str, str] | None:
	"""(scheme, rest) for a well-formed URI string, else None. Rejects traversal and controls, and
	``<>"'`` unless ``allow_markup`` (supporting-file URIs are never stored: the import skips files
	whose path holds ``<`` or ``>`` with a warning instead of refusing the whole skill)."""
	if not isinstance(uri, str) or not uri or len(uri) > MAX_URI_LENGTH:
		return None
	match = _SCHEME_RE.match(uri)
	if not match:
		return None
	scheme, rest = match.group(1).lower(), match.group(2)
	patterns = [_CONTROL_RE, _ENCODED_SEPARATOR_RE]
	if not allow_markup:
		patterns.append(_MARKUP_RE)
	if not rest or any(rx.search(rest) for rx in patterns):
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


def _decode_rel_path(raw: str) -> str | None:
	"""The percent-decoded file path (``my%20notes.md`` -> ``my notes.md``), or None when it is not UTF-8.

	Frappe percent-encodes every file URI (``quote(path, safe="/")``). The URI itself is kept as the
	server wrote it, because that is what ``resources/read`` expects. Only the name Huf stores is
	decoded. ``%2e``, ``%2f`` and ``%5c`` never get here: ``_split_uri`` refuses them.
	"""
	try:
		return unquote(raw, errors="strict")
	except UnicodeDecodeError:
		return None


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
