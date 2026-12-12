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

Bounds (one snapshot): ``read_skill_snapshot`` fetches SKILL.md and every wanted file in ONE MCP
session (one ``initialize`` handshake), with a bounded number of reads in flight
(``SNAPSHOT_CONCURRENCY``) and an overall ``asyncio.wait_for`` deadline (``SnapshotTimeout`` when it
passes). Size caps are checked per file and as a running total as each read completes, so the
fetch stops as soon as a cap is crossed. The MCP SDK hands a resource back only once the whole
response has been received and parsed, so a single oversized response is still buffered before
``ResourceTooLarge`` fires; the deadline bounds the time that can cost, and the per-request
timeout of the MCP Server record bounds each read. Streaming a cap into the transport would need a
change inside the SDK or ``mcp_client.py``, which is out of scope.
"""

from __future__ import annotations

import asyncio
import contextvars
import hashlib
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from huf.ai.mcp_client import MCP_UNTRUSTED_NOTE, execute_with_mcp_session
from huf.ai.mcp_support.failure_hints import explain_failure, http_status
from huf.ai.mcp_support.loop_guard import check_not_own_endpoint
from huf.ai.mcp_support.resource_io import (
	_list_resources_op,
	_read_text_op,
)
from huf.ai.mcp_support.resource_types import (
	DEFAULT_MAX_FILE_BYTES,
	INDEX_URI,
	MAX_SKILL_BYTES,
	MAX_SKILL_FILES,
	MODE_INDEX,
	MODE_RESOURCES,
	MODE_SEP2640,
	SKILL_FILE_NAME,
	SKILLS_EXTENSION_ID,
	NotTextResource,
	ResourceTooLarge,
	SessionLost,
	SizeMismatch,
	SkillDiscoveryError,
	SkillEntry,
	SkillFile,
	SkillNotFound,
	_check_uri,
)
from huf.ai.mcp_support.skill_discovery import _discover_op, _get_skill_op

__all__ = [
	"DEFAULT_MAX_FILE_BYTES",
	"INDEX_URI",
	"MAX_SKILL_BYTES",
	"MAX_SKILL_FILES",
	"MCP_UNTRUSTED_NOTE",  # re-exported: callers label anything read here with it
	"MODE_INDEX",
	"MODE_RESOURCES",
	"MODE_SEP2640",
	"SKILLS_EXTENSION_ID",
	"SKILL_FILE_NAME",
	"NotTextResource",
	"ResourceTooLarge",
	"SizeMismatch",
	"SkillDiscoveryError",
	"SkillEntry",
	"SkillFile",
	"SkillNotFound",
	"SkillSnapshotData",
	"SnapshotTimeout",
	"SnapshotTooLarge",
	"discover_skills",
	"get_skill",
	"list_resources",
	"read_skill_snapshot",
	"read_text_resource",
]

SESSION_ENDED_MESSAGE = (
	"The connection to the MCP server ended without an error message. The server probably refused a "
	"request; update the mcp package that Huf uses to see why."
)
HTTP_BAD_REQUEST = 400
SNAPSHOT_CONCURRENCY = 8
DEFAULT_SNAPSHOT_DEADLINE_SECONDS = 120.0


class SnapshotTimeout(SkillDiscoveryError):
	"""The whole snapshot did not arrive before its overall deadline."""


class SnapshotTooLarge(ResourceTooLarge):
	"""The supporting files read so far already add up to more than the caller's total cap."""


@dataclass
class SkillSnapshotData:
	"""What one snapshot session fetched. ``skill_md`` is None when nothing was read (the entry is
	unsupported, or the server answered with a different skill than requested)."""

	entry: SkillEntry
	skill_md: str | None = None
	texts: dict[str, str] = field(default_factory=dict)  # file URI -> text
	skipped: dict[str, str] = field(default_factory=dict)  # file URI -> "not_text" | "too_large"


# Chooses which supporting files to read once SKILL.md is in hand. Runs inside the session, so it
# must be quick and must not do I/O. It may raise: the error is re-raised to the caller unchanged.
PlanFn = Callable[[SkillEntry, str], list[SkillFile]]


# --------------------------------------------------------------------------- running operations


def _run(coro):
	"""Run a coroutine from sync code (whitelisted API methods are sync)."""
	try:
		asyncio.get_running_loop()
	except RuntimeError:
		return asyncio.run(coro)
	import concurrent.futures

	# Carry the caller's context (frappe.local) into the helper thread.
	ctx = contextvars.copy_context()
	with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
		return pool.submit(ctx.run, asyncio.run, coro).result()


@dataclass
class _Failed:
	error: Exception


class _PlanError(Exception):
	"""Wraps whatever the caller's plan function raised so ``_call`` can hand it back unwrapped."""

	def __init__(self, original: Exception):
		super().__init__(str(original))
		self.original = original


async def _call(server_doc, operation):
	"""Run ``operation(session)`` on this server and re-raise our own errors with their type.

	``execute_with_mcp_session`` logs and re-wraps every exception as a plain ``Exception``, which
	would turn "not found" or "too large" into error-log noise. So the operation hands its own
	``SkillDiscoveryError`` back as a value and it is raised here, outside the session.
	"""

	async def guarded(session):
		try:
			return await operation(session)
		except (SkillDiscoveryError, _PlanError) as exc:
			return _Failed(exc.original if isinstance(exc, _PlanError) else exc)

	check_not_own_endpoint(server_doc)
	try:
		outcome = await execute_with_mcp_session(server_doc, guarded)
	except (SkillDiscoveryError, asyncio.TimeoutError, TimeoutError):
		raise
	except Exception as exc:
		hint = await explain_failure(server_doc, exc)
		silent = not str(exc).strip()  # mcp<2 closes the session on an HTTP error and says nothing
		lost = http_status(exc) == HTTP_BAD_REQUEST or silent
		if hint or silent:
			raise (SessionLost if lost else SkillDiscoveryError)(hint or SESSION_ENDED_MESSAGE) from exc
		raise
	if isinstance(outcome, _Failed):
		raise outcome.error
	return outcome


async def _with_get_fallback(server_doc, operation):
	"""``_call`` an operation built by ``operation(use_get)``; if ``skills/get`` kills the session, once
	more in a new session without it."""
	try:
		return await _call(server_doc, operation(True))
	except SessionLost:
		return await _call(server_doc, operation(False))


# --------------------------------------------------------------------------- snapshot


async def _read_many(session, items: list[SkillFile], max_file_bytes, max_total_bytes, concurrency):
	"""Read ``items`` with at most ``concurrency`` reads in flight; stop at the first hard failure.

	The SDK buffers a whole response before the per-file cap is checked, so only files whose size the
	server declared (and that fit the cap) are read in parallel. Files of unknown size are read one
	at a time, after the others, so a hostile server cannot make ``concurrency`` huge bodies
	arrive at once.
	"""
	texts: dict[str, str] = {}
	skipped: dict[str, str] = {}
	total = 0
	stop = False

	async def one(item: SkillFile, gate):
		nonlocal total, stop
		async with gate:
			if stop:  # another read already crossed a cap: do not start more
				return
			try:
				text = await _read_text_op(session, item.uri, max_file_bytes, _verified_size(item))
			except NotTextResource:
				skipped[item.uri] = "not_text"
				return
			except ResourceTooLarge:
				skipped[item.uri] = "too_large"
				return
		total += len(text.encode("utf-8"))
		if max_total_bytes and total > max_total_bytes:
			stop = True
			raise SnapshotTooLarge(f"The files read so far are over the {max_total_bytes} byte limit.")
		texts[item.uri] = text

	async def run(batch: list[SkillFile], width: int):
		gate = asyncio.Semaphore(max(1, int(width)))
		tasks = [asyncio.ensure_future(one(item, gate)) for item in batch]
		try:
			await asyncio.gather(*tasks)
		except BaseException:
			for task in tasks:
				task.cancel()
			await asyncio.gather(*tasks, return_exceptions=True)
			raise

	sized = [f for f in items if _declared_size(f) is not None]
	unsized = [f for f in items if _declared_size(f) is None]
	await run(sized, concurrency)
	await run(unsized, 1)
	return texts, skipped


def _verified_size(item: SkillFile) -> int | None:
	"""The size a read must match: only a skills entry (it carries a digest) makes that promise.

	The index and scan shapes take ``size`` from ``resources/list`` hints, which are not a contract.
	"""
	return _declared_size(item) if item.digest else None


def _declared_size(item: SkillFile) -> int | None:
	size = getattr(item, "size", None)
	return size if isinstance(size, int) and not isinstance(size, bool) and size >= 0 else None


async def _snapshot_op(session, uri, plan, max_file_bytes, max_total_bytes, concurrency, use_get=True):
	entry = await _get_skill_op(session, uri, use_get)
	data = SkillSnapshotData(entry=entry)
	if not entry.supported or entry.uri != uri:
		return data
	own = next((f for f in entry.files if f.uri == entry.uri), None)
	data.skill_md = await _read_text_op(
		session, entry.uri, max_file_bytes, _verified_size(own) if own is not None else None
	)
	if plan is None:
		wanted = [f for f in entry.files if f.uri != entry.uri]
	else:
		try:
			wanted = plan(entry, data.skill_md)
		except Exception as exc:
			raise _PlanError(exc) from exc
	data.texts, data.skipped = await _read_many(session, wanted, max_file_bytes, max_total_bytes, concurrency)
	return data


async def read_skill_snapshot_async(
	server_doc,
	uri: str,
	plan: PlanFn | None = None,
	*,
	max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
	max_total_bytes: int | None = None,
	concurrency: int = SNAPSHOT_CONCURRENCY,
	deadline: float | None = DEFAULT_SNAPSHOT_DEADLINE_SECONDS,
) -> SkillSnapshotData:
	"""Fetch one skill (entry, SKILL.md and the files ``plan`` selects) in a single MCP session.

	``plan(entry, skill_md_text)`` returns the supporting files to read; by default every file of
	the entry except SKILL.md. Raises ``SnapshotTimeout`` when ``deadline`` seconds pass first and
	``SkillNotFound`` / ``ResourceTooLarge`` / ``NotTextResource`` as the single reads do (for
	SKILL.md itself). Nothing is cached or stored.
	"""
	_check_uri(uri)

	def operation(use_get):
		async def run(session):
			return await _snapshot_op(
				session, uri, plan, max_file_bytes, max_total_bytes, concurrency, use_get
			)

		return run

	started = time.monotonic()
	try:
		return await asyncio.wait_for(_with_get_fallback(server_doc, operation), timeout=deadline)
	except (asyncio.TimeoutError, TimeoutError) as exc:
		if deadline and time.monotonic() - started >= deadline * 0.99:
			raise SnapshotTimeout(
				f"The server did not deliver the skill within {deadline:g} seconds."
			) from exc
		raise


def read_skill_snapshot(server_doc, uri: str, plan: PlanFn | None = None, **kwargs) -> SkillSnapshotData:
	return _run(read_skill_snapshot_async(server_doc, uri, plan, **kwargs))


# --------------------------------------------------------------------------- public API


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

	def operation(use_get):
		async def run(session):
			return await _get_skill_op(session, uri, use_get)

		return run

	return await _with_get_fallback(server_doc, operation)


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
