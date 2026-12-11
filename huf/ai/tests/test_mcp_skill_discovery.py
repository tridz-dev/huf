# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Layer A tests (no site needed) for ``huf.ai.mcp_support.resources``.

Two groups:

* Unit tests with a fake MCP session that cover the three discovery shapes, pagination, the
  size and file-count limits, the ``"dynamic"`` refusal, grouping of reference files by URI
  prefix, and the same-server rule.
* Integration tests that start ``fixtures/skill_mcp_server.py`` on a free localhost port and run
  the real client path (``execute_with_mcp_session`` and the installed ``mcp`` SDK) against it
  in each shape.

SDK finding recorded here (verified 2026-12-10 against mcp 1.30.0 and mcp 2.3.0): a raw
``skills/list`` through ``session.send_request`` with a custom ``types.Request`` subclass works on
both major versions, provided the result type declares its fields (mcp>=2 drops undeclared
result keys). Run these tests under an mcp<2 interpreter as well as mcp>=2 to re-check::

    <bench>/env/bin/python -I -m pytest huf/ai/tests/test_mcp_skill_discovery.py
"""

import asyncio
import hashlib
import json
import os
import pathlib
import socket
import subprocess
import sys
import time
import urllib.request
from types import SimpleNamespace

import pytest

from huf.ai.mcp_support import resources as res

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "skill_mcp_server.py"
REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
SERVER_DOC = SimpleNamespace(name="srv-1", server_url="http://unused")


def _sha(text: str) -> str:
	return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


class FakeSession:
	"""Just enough of ``ClientSession`` for the discovery code."""

	def __init__(
		self,
		resources=None,
		files=None,
		extensions=None,
		skills_pages=None,
		skills_get=None,
		resource_pages=1,
	):
		self.server_capabilities = {"resources": {}, "extensions": extensions or None}
		self._resources = resources or []
		self._files = files or {}
		self._skills_pages = skills_pages  # list of result dicts, or an Exception
		self._skills_get = skills_get
		self._resource_pages = resource_pages
		self.sent = []
		self.reads = []

	async def list_resources(self, cursor=None, *, params=None):
		cursor = cursor or (params.cursor if params is not None else None)
		size = max(1, -(-len(self._resources) // self._resource_pages))
		start = int(cursor) if cursor else 0
		page = {"resources": self._resources[start : start + size]}
		if start + size < len(self._resources):
			page["nextCursor"] = str(start + size)
		return page

	async def read_resource(self, uri):
		self.reads.append(uri)
		value = self._files.get(uri)
		if isinstance(value, Exception):
			raise value
		if value is None:
			raise ValueError(f"unknown resource {uri}")
		return {"contents": [dict(uri=uri, **value)]}

	async def send_request(self, request, result_type):
		self.sent.append((request.method, request.params))
		if request.method == "skills/list":
			if isinstance(self._skills_pages, Exception):
				raise self._skills_pages
			cursor = (request.params or {}).get("cursor")
			index = int(cursor) if cursor else 0
			return result_type.model_validate(self._skills_pages[index])
		if isinstance(self._skills_get, Exception):
			raise self._skills_get
		return result_type.model_validate(self._skills_get)


@pytest.fixture
def use_session(monkeypatch):
	"""Route ``execute_with_mcp_session`` to a fake session and record the server docs used."""
	used = []

	def install(session):
		async def fake_execute(server_doc, operation, idempotent=True):
			used.append(server_doc)
			return await operation(session)

		monkeypatch.setattr(res, "execute_with_mcp_session", fake_execute)
		return used

	return install


def _sep_entry(path="acme/pdf", n_files=2, size=10, dynamic=False, **overrides):
	uri = f"skill://{path}/SKILL.md"
	name = path.rsplit("/", 1)[-1]
	resources = [
		{"uri": uri, "digest": _sha("skill"), "size": size},
		*[
			{"uri": f"skill://{path}/references/r{i}.md", "digest": _sha(str(i)), "size": size}
			for i in range(n_files - 1)
		],
	]
	entry = {
		"uri": uri,
		"frontmatter": {"name": name, "description": f"{name} skill"},
		"resources": "dynamic" if dynamic else resources,
	}
	entry.update(overrides)
	return entry


def _resource(uri, size=None, description=None, mime="text/markdown", meta=None):
	row = {"uri": uri, "name": uri.rsplit("/", 1)[-1], "mimeType": mime}
	if size is not None:
		row["size"] = size
	if description:
		row["description"] = description
	if meta:
		row["_meta"] = meta
	return row


# --------------------------------------------------------------------------- list / read


def test_list_resources_follows_next_cursor_and_reads_meta_size(use_session):
	rows = [_resource(f"skill://a/s{i}/SKILL.md", size=i) for i in range(5)]
	rows[0] = _resource("skill://a/s0/SKILL.md", meta={"size": 77})
	session = FakeSession(resources=rows, resource_pages=3)
	use_session(session)

	listed = res.list_resources(SERVER_DOC)

	assert [r["uri"] for r in listed] == [r["uri"] for r in rows]
	assert listed[0]["size"] == 77
	assert listed[3]["size"] == 3
	assert listed[0]["mime_type"] == "text/markdown"


def test_list_resources_stops_on_a_repeated_cursor(use_session):
	class Looping(FakeSession):
		async def list_resources(self, cursor=None, *, params=None):
			return {"resources": [_resource("skill://a/b/SKILL.md")], "nextCursor": "same"}

	use_session(Looping())
	with pytest.raises(res.SkillDiscoveryError, match="repeated"):
		res.list_resources(SERVER_DOC)


def test_read_text_resource_returns_text(use_session):
	uri = "skill://a/b/SKILL.md"
	use_session(FakeSession(files={uri: {"text": "héllo", "mimeType": "text/markdown"}}))
	assert res.read_text_resource(SERVER_DOC, uri, 100) == "héllo"


def test_read_text_resource_enforces_the_byte_limit_on_encoded_size(use_session):
	uri = "skill://a/b/SKILL.md"
	use_session(FakeSession(files={uri: {"text": "é" * 6}}))  # 12 bytes, 6 characters
	with pytest.raises(res.ResourceTooLarge):
		res.read_text_resource(SERVER_DOC, uri, 10)
	assert res.read_text_resource(SERVER_DOC, uri, 12) == "é" * 6


def test_read_text_resource_refuses_binary_content(use_session):
	uri = "skill://a/b/logo.png"
	use_session(FakeSession(files={uri: {"blob": "AAAA", "mimeType": "image/png"}}))
	with pytest.raises(res.NotTextResource):
		res.read_text_resource(SERVER_DOC, uri, 100)


@pytest.mark.parametrize(
	"uri",
	[
		"",
		"no-scheme/SKILL.md",
		"skill://a/../b/SKILL.md",
		"skill://a//b/SKILL.md",
		"skill://a/%2e%2e/SKILL.md",
		"skill://a/b c/SKILL.md",
		"skill://a/b?x=1",
		"skill://a\\b",
		"skill://a<b>/demo/SKILL.md",
		'skill://a"b/SKILL.md',
		"skill://a'b/SKILL.md",
		"x" * 3000,
	],
)
def test_read_text_resource_rejects_malformed_uris_without_opening_a_session(uri, use_session):
	session = FakeSession()
	used = use_session(session)
	with pytest.raises(res.SkillDiscoveryError):
		res.read_text_resource(SERVER_DOC, uri, 100)
	assert used == [] and session.reads == []


@pytest.mark.parametrize("bad", [0, -1, True, "5"])
def test_read_text_resource_needs_a_positive_integer_limit(bad):
	with pytest.raises(res.SkillDiscoveryError):
		res.read_text_resource(SERVER_DOC, "skill://a/b/SKILL.md", bad)


# --------------------------------------------------------------------------- shape (i): SEP-2640


def test_sep_listing_paginates_and_keeps_digests_sizes_and_frontmatter(use_session):
	first, second = _sep_entry("acme/pdf", n_files=3, size=40), _sep_entry("acme/docx", n_files=1)
	session = FakeSession(
		extensions={res.SKILLS_EXTENSION_ID: {}},
		skills_pages=[
			{"resultType": "complete", "skills": [first], "nextCursor": "1"},
			{"resultType": "complete", "skills": [second]},
		],
	)
	use_session(session)

	entries = res.discover_skills(SERVER_DOC)

	assert [e.discovery_mode for e in entries] == ["sep2640", "sep2640"]
	pdf, docx = entries
	assert (pdf.uri, pdf.skill_path, pdf.name) == ("skill://acme/pdf/SKILL.md", "acme/pdf", "pdf")
	assert pdf.description == "pdf skill"
	assert pdf.frontmatter == {"name": "pdf", "description": "pdf skill"}
	assert [f.rel_path for f in pdf.files] == [
		"SKILL.md",
		"references/r0.md",
		"references/r1.md",
	]
	assert pdf.files[0].digest == _sha("skill") and pdf.files[0].size == 40
	assert pdf.supported and pdf.declared_bytes == 120
	assert docx.name == "docx"
	assert [m for m, _ in session.sent] == ["skills/list", "skills/list"]
	assert session.sent[1][1] == {"cursor": "1"}
	assert session.reads == []  # discovery never fetches file content


def test_sep_is_not_tried_when_the_extension_is_not_declared(use_session):
	session = FakeSession(
		extensions={"io.example/other": {}},
		resources=[_resource("skill://a/b/SKILL.md")],
		files={"skill://index.json": ValueError("no index")},
	)
	use_session(session)
	entries = res.discover_skills(SERVER_DOC)
	assert session.sent == []
	assert [e.discovery_mode for e in entries] == ["resources"]


def test_sep_dynamic_resources_are_unsupported_with_a_reason(use_session):
	session = FakeSession(
		extensions={res.SKILLS_EXTENSION_ID: {}},
		skills_pages=[{"skills": [_sep_entry("a/live", dynamic=True), _sep_entry("a/ok")]}],
	)
	use_session(session)
	live, ok = res.discover_skills(SERVER_DOC)
	assert not live.supported and "dynamic" in live.unsupported_reason
	assert live.files == []
	assert ok.supported


def test_sep_entry_over_the_file_limit_is_unsupported(use_session):
	session = FakeSession(
		extensions={res.SKILLS_EXTENSION_ID: {}},
		skills_pages=[{"skills": [_sep_entry("a/big", n_files=513, size=1)]}],
	)
	use_session(session)
	(entry,) = res.discover_skills(SERVER_DOC)
	assert not entry.supported and "513 files" in entry.unsupported_reason
	assert entry.files == []

	session._skills_pages = [{"skills": [_sep_entry("a/ok", n_files=512, size=1)]}]
	(entry,) = res.discover_skills(SERVER_DOC)
	assert entry.supported and len(entry.files) == 512


def test_sep_entry_over_the_byte_limit_is_unsupported(use_session):
	limit = res.MAX_SKILL_BYTES
	session = FakeSession(
		extensions={res.SKILLS_EXTENSION_ID: {}},
		skills_pages=[
			{
				"skills": [
					_sep_entry("a/heavy", n_files=2, size=limit // 2 + 1),
					_sep_entry("a/exact", n_files=2, size=limit // 2),
				]
			}
		],
	)
	use_session(session)
	heavy, exact = res.discover_skills(SERVER_DOC)
	assert not heavy.supported and "bytes" in heavy.unsupported_reason
	assert exact.supported and exact.declared_bytes == limit


def test_sep_entry_is_unsupported_when_it_breaks_the_structural_rules(use_session):
	other_scheme = _sep_entry("a/mixed")
	other_scheme["resources"][1]["uri"] = "https://elsewhere.example/references/r0.md"
	sibling = _sep_entry("a/escape")
	sibling["resources"][1]["uri"] = "skill://a/other/references/r0.md"
	no_digest = _sep_entry("a/nodigest")
	del no_digest["resources"][1]["digest"]
	no_skill_md = _sep_entry("a/nomd")
	no_skill_md["resources"] = no_skill_md["resources"][1:]
	duplicate = _sep_entry("a/dup")
	duplicate["resources"].append(dict(duplicate["resources"][0]))
	no_front = _sep_entry("a/nofront", frontmatter=None)
	session = FakeSession(
		extensions={res.SKILLS_EXTENSION_ID: {}},
		skills_pages=[{"skills": [other_scheme, sibling, no_digest, no_skill_md, duplicate, no_front]}],
	)
	use_session(session)
	entries = res.discover_skills(SERVER_DOC)
	assert len(entries) == 6
	assert all(not e.supported for e in entries)
	assert all(e.files == [] for e in entries)


def test_sep_skips_entries_without_a_usable_skill_uri(use_session):
	bad_uri = _sep_entry("a/ok", uri="skill://a/../x/SKILL.md")
	not_md = _sep_entry("a/ok", uri="skill://a/ok/README.md")
	session = FakeSession(
		extensions={res.SKILLS_EXTENSION_ID: {}},
		skills_pages=[{"skills": ["junk", None, 5, bad_uri, not_md, _sep_entry("a/fine")]}],
		resources=[],
		files={"skill://index.json": ValueError("none")},
	)
	use_session(session)
	entries = res.discover_skills(SERVER_DOC)
	assert [e.skill_path for e in entries] == ["a/fine"]


def test_sep_name_that_differs_from_the_last_uri_segment_is_unsupported(use_session):
	"""SEP-2640: the final segment of the URI MUST equal frontmatter.name. Not a warning."""
	entry = _sep_entry("a/pdf")
	entry["frontmatter"]["name"] = "pdf-tools"
	use_session(FakeSession(extensions={res.SKILLS_EXTENSION_ID: {}}, skills_pages=[{"skills": [entry]}]))
	(found,) = res.discover_skills(SERVER_DOC)
	assert not found.supported and found.name == "pdf-tools" and found.files == []
	assert "differs from the last URI segment" in found.unsupported_reason
	assert not found.warnings


def test_sep_frontmatter_without_a_name_is_unsupported(use_session):
	entry = _sep_entry("a/pdf")
	del entry["frontmatter"]["name"]
	use_session(FakeSession(extensions={res.SKILLS_EXTENSION_ID: {}}, skills_pages=[{"skills": [entry]}]))
	(found,) = res.discover_skills(SERVER_DOC)
	assert not found.supported and "no name" in found.unsupported_reason


def test_sep_failure_or_empty_listing_falls_through_to_the_index(use_session):
	index = {
		"skills": [
			{
				"name": "figma-use",
				"type": "skill-md",
				"description": "d",
				"url": "skill://f/figma-use/SKILL.md",
			}
		]
	}
	for sep_outcome in (ValueError("method not found"), [{"skills": []}]):
		session = FakeSession(
			extensions={res.SKILLS_EXTENSION_ID: {}},
			skills_pages=sep_outcome,
			resources=[_resource("skill://f/figma-use/SKILL.md", size=5)],
			files={"skill://index.json": {"text": json.dumps(index)}},
		)
		use_session(session)
		(entry,) = res.discover_skills(SERVER_DOC)
		assert entry.discovery_mode == "index"
		assert [m for m, _ in session.sent] == ["skills/list"]


# --------------------------------------------------------------------------- shape (ii): index


def test_index_mode_groups_reference_files_by_uri_prefix(use_session):
	index = {
		"$schema": "x",
		"skills": [
			{
				"name": "figma-use",
				"type": "skill-md",
				"description": "Use Figma",
				"url": "skill://figma/figma-use/SKILL.md",
			},
			{
				"name": "figma-gen",
				"type": "skill-md",
				"description": "Gen",
				"url": "figma/figma-gen/SKILL.md",
			},
			{"name": "zip", "type": "archive", "url": "skill://figma/zip.tar.gz"},
			{"name": "evil", "type": "skill-md", "url": "https://evil.example/x/SKILL.md"},
			{"name": "traversal", "type": "skill-md", "url": "skill://a/../b/SKILL.md"},
		],
	}
	listing = [
		_resource("skill://index.json", mime=None),
		_resource("skill://figma/figma-use/SKILL.md", size=100),
		_resource("skill://figma/figma-use/references/gotchas.md", size=55),
		_resource("skill://figma/figma-use/references/deep/nested.md", size=5),
		_resource("skill://figma/figma-gen/SKILL.md", size=200),
		_resource("skill://figma/figma-gen/references/layout.md", size=7),
		_resource("file://figma/docs/overview.md", size=9),
		_resource("skill://other/unrelated/references/x.md", size=1),
	]
	session = FakeSession(
		resources=listing, resource_pages=4, files={"skill://index.json": {"text": json.dumps(index)}}
	)
	use_session(session)

	use, gen = res.discover_skills(SERVER_DOC)

	assert (use.name, use.description, use.discovery_mode) == ("figma-use", "Use Figma", "index")
	assert use.frontmatter is None
	assert [(f.rel_path, f.size, f.digest) for f in use.files] == [
		("SKILL.md", 100, None),
		("references/deep/nested.md", 5, None),
		("references/gotchas.md", 55, None),
	]
	assert [f.rel_path for f in gen.files] == ["SKILL.md", "references/layout.md"]
	assert gen.uri == "skill://figma/figma-gen/SKILL.md"  # relative index url resolved
	assert use.files[1].mime_type == "text/markdown"


def test_nested_skills_each_own_their_files(use_session):
	index = {
		"skills": [
			{"type": "skill-md", "url": "skill://org/outer/SKILL.md"},
			{"type": "skill-md", "url": "skill://org/outer/inner/SKILL.md"},
		]
	}
	listing = [
		_resource("skill://org/outer/SKILL.md", size=1),
		_resource("skill://org/outer/references/a.md", size=2),
		_resource("skill://org/outer/inner/SKILL.md", size=3),
		_resource("skill://org/outer/inner/references/b.md", size=4),
	]
	use_session(FakeSession(resources=listing, files={"skill://index.json": {"text": json.dumps(index)}}))
	outer, inner = res.discover_skills(SERVER_DOC)
	assert [f.rel_path for f in outer.files] == ["SKILL.md", "references/a.md"]
	assert [f.rel_path for f in inner.files] == ["SKILL.md", "references/b.md"]
	assert (outer.name, inner.name) == ("outer", "inner")  # no name in the index: last segment


def test_index_mode_lists_skill_md_even_when_resources_list_omits_it(use_session):
	index = {"skills": [{"type": "skill-md", "name": "solo", "url": "skill://org/solo/SKILL.md"}]}
	use_session(FakeSession(files={"skill://index.json": {"text": json.dumps(index)}}))
	(entry,) = res.discover_skills(SERVER_DOC)
	assert [(f.uri, f.rel_path, f.size) for f in entry.files] == [
		("skill://org/solo/SKILL.md", "SKILL.md", None)
	]


@pytest.mark.parametrize(
	"index_content", [{"text": "not json"}, {"text": "{}"}, {"text": "[]"}, {"blob": "AA"}]
)
def test_a_bad_index_falls_through_to_the_resources_scan(use_session, index_content):
	session = FakeSession(
		resources=[_resource("skill://o/s/SKILL.md", size=1)],
		files={"skill://index.json": index_content},
	)
	use_session(session)
	(entry,) = res.discover_skills(SERVER_DOC)
	assert entry.discovery_mode == "resources"


def test_index_over_the_file_limit_is_unsupported(use_session):
	index = {"skills": [{"type": "skill-md", "url": "skill://o/s/SKILL.md"}]}
	listing = [_resource(f"skill://o/s/references/f{i}.md", size=1) for i in range(512)]
	listing.append(_resource("skill://o/s/SKILL.md", size=1))  # the 513th file
	use_session(FakeSession(resources=listing, files={"skill://index.json": {"text": json.dumps(index)}}))
	(entry,) = res.discover_skills(SERVER_DOC)
	assert not entry.supported and "513 files" in entry.unsupported_reason


# --------------------------------------------------------------------------- shape (iii): scan


def test_resources_scan_finds_skill_md_and_groups_files(use_session):
	listing = [
		_resource("skill://figma/figma-use/SKILL.md", size=10, description="Use Figma"),
		_resource("skill://figma/figma-use/references/gotchas.md", size=20),
		_resource("skill://figma/figma-gen/SKILL.md", size=30),
		_resource("skill://index.json", mime=None),
		_resource("file://figma/docs/SKILL.md", size=1),  # not skill:// : not a skill
		_resource("skill://SKILL.md", size=1),  # no skill path
		_resource("skill://figma/figma-use/skill.md", size=1),  # wrong case
	]
	use_session(
		FakeSession(resources=listing, resource_pages=3, files={"skill://index.json": ValueError("none")})
	)
	use, gen = res.discover_skills(SERVER_DOC)
	assert [e.discovery_mode for e in (use, gen)] == ["resources", "resources"]
	assert (use.name, use.skill_path, use.description) == ("figma-use", "figma/figma-use", "Use Figma")
	assert [(f.rel_path, f.size) for f in use.files] == [
		("SKILL.md", 10),
		("references/gotchas.md", 20),
		("skill.md", 1),
	]
	assert [f.rel_path for f in gen.files] == ["SKILL.md"]


def test_a_server_without_skills_yields_an_empty_list(use_session):
	use_session(
		FakeSession(resources=[_resource("file://x/y.md")], files={"skill://index.json": ValueError("x")})
	)
	assert res.discover_skills(SERVER_DOC) == []


def test_resources_scan_marks_oversized_skills_unsupported(use_session):
	listing = [
		_resource("skill://o/s/SKILL.md", size=res.MAX_SKILL_BYTES),
		_resource("skill://o/s/references/x.md", size=1),
	]
	use_session(FakeSession(resources=listing, files={"skill://index.json": ValueError("x")}))
	(entry,) = res.discover_skills(SERVER_DOC)
	assert not entry.supported and "bytes" in entry.unsupported_reason


# --------------------------------------------------------------------------- get_skill


def test_get_skill_uses_skills_get_when_the_extension_is_declared(use_session):
	uri = "skill://acme/pdf/SKILL.md"
	session = FakeSession(
		extensions={res.SKILLS_EXTENSION_ID: {}},
		skills_get={"resultType": "complete", "skill": _sep_entry("acme/pdf")},
	)
	use_session(session)
	entry = res.get_skill(SERVER_DOC, uri)
	assert entry.discovery_mode == "sep2640" and entry.uri == uri
	assert session.sent == [("skills/get", {"uri": uri})]


def test_get_skill_falls_back_to_discovery_when_skills_get_fails(use_session):
	uri = "skill://acme/pdf/SKILL.md"
	session = FakeSession(
		extensions={res.SKILLS_EXTENSION_ID: {}},
		skills_get=ValueError("invalid params"),
		skills_pages=[{"skills": [_sep_entry("acme/pdf")]}],
	)
	use_session(session)
	assert res.get_skill(SERVER_DOC, uri).discovery_mode == "sep2640"
	assert [m for m, _ in session.sent] == ["skills/get", "skills/list"]


def test_get_skill_synthesizes_the_entry_without_the_extension(use_session):
	session = FakeSession(
		resources=[
			_resource("skill://o/a/SKILL.md", size=1),
			_resource("skill://o/b/SKILL.md", size=2),
			_resource("skill://o/b/references/r.md", size=3),
		],
		files={"skill://index.json": ValueError("none")},
	)
	use_session(session)
	entry = res.get_skill(SERVER_DOC, "skill://o/b/SKILL.md")
	assert entry.name == "b" and [f.rel_path for f in entry.files] == ["SKILL.md", "references/r.md"]
	assert session.sent == []


def test_get_skill_raises_when_the_server_does_not_serve_the_uri(use_session):
	use_session(FakeSession(resources=[], files={"skill://index.json": ValueError("none")}))
	with pytest.raises(res.SkillNotFound):
		res.get_skill(SERVER_DOC, "skill://o/missing/SKILL.md")


# --------------------------------------------------------------------------- one-session snapshot


def _snapshot_session(count=20, text="body", sized=True):
	prefix = "skill://acme/pdf/"
	files = {prefix + "SKILL.md": {"text": "# skill"}}
	rows = [_resource(prefix + "SKILL.md")]
	for i in range(count):
		uri = f"{prefix}references/r{i:02d}.md"
		files[uri] = {"text": text}
		rows.append(_resource(uri, size=len(text) if sized else None))
	return FakeSession(resources=rows, files=files), prefix + "SKILL.md"


def test_snapshot_reads_skill_md_and_every_file_in_one_session(monkeypatch):
	session, uri = _snapshot_session(20)
	opened = []

	async def fake_execute(server_doc, operation, idempotent=True):
		opened.append(server_doc)
		return await operation(session)

	monkeypatch.setattr(res, "execute_with_mcp_session", fake_execute)
	data = res.read_skill_snapshot(SERVER_DOC, uri)

	assert len(opened) == 1
	assert data.skill_md == "# skill"
	assert sorted(data.texts) == sorted(f.uri for f in data.entry.files if f.uri != uri)
	assert len(data.texts) == 20 and data.skipped == {}


def _peak_reads_in_flight(monkeypatch, session, uri, **kwargs):
	state = {"now": 0, "peak": 0}
	real = session.read_resource

	async def slow_read(read_uri):
		state["now"] += 1
		state["peak"] = max(state["peak"], state["now"])
		await asyncio.sleep(0.005)
		try:
			return await real(read_uri)
		finally:
			state["now"] -= 1

	session.read_resource = slow_read

	async def fake_execute(server_doc, operation, idempotent=True):
		return await operation(session)

	monkeypatch.setattr(res, "execute_with_mcp_session", fake_execute)
	data = res.read_skill_snapshot(SERVER_DOC, uri, **kwargs)
	return data, state["peak"]


def test_snapshot_reads_files_of_unknown_size_one_at_a_time(monkeypatch):
	# The SDK buffers a whole response before the cap is checked: no parallel reads of unknown size.
	session, uri = _snapshot_session(12, sized=False)
	data, peak = _peak_reads_in_flight(monkeypatch, session, uri, concurrency=8)
	assert len(data.texts) == 12
	assert peak == 1


def test_snapshot_parallelises_declared_sizes_only(monkeypatch):
	session, uri = _snapshot_session(12, sized=True)
	for row in session._resources[7:]:  # six files without a declared size
		row.pop("size", None)
	data, peak = _peak_reads_in_flight(monkeypatch, session, uri, concurrency=4)
	assert len(data.texts) == 12
	assert 1 < peak <= 5  # declared files four at a time (SKILL.md is read first), the rest singly


def test_snapshot_bounds_the_reads_in_flight(monkeypatch):
	session, uri = _snapshot_session(40)
	state = {"now": 0, "peak": 0}
	real = session.read_resource

	async def slow_read(read_uri):
		state["now"] += 1
		state["peak"] = max(state["peak"], state["now"])
		await asyncio.sleep(0.005)
		try:
			return await real(read_uri)
		finally:
			state["now"] -= 1

	session.read_resource = slow_read

	async def fake_execute(server_doc, operation, idempotent=True):
		return await operation(session)

	monkeypatch.setattr(res, "execute_with_mcp_session", fake_execute)
	data = res.read_skill_snapshot(SERVER_DOC, uri, concurrency=3)
	assert len(data.texts) == 40
	assert 1 < state["peak"] <= 4  # three file reads at a time (SKILL.md is read before them)


def test_snapshot_plan_chooses_the_files_and_its_errors_come_back_unchanged(use_session):
	session, uri = _snapshot_session(5)
	use_session(session)

	def only_two(entry, skill_md):
		assert skill_md == "# skill"
		return [f for f in entry.files if f.rel_path in ("references/r01.md", "references/r03.md")]

	data = res.read_skill_snapshot(SERVER_DOC, uri, only_two)
	assert sorted(p.rsplit("/", 1)[-1] for p in data.texts) == ["r01.md", "r03.md"]

	class Refused(Exception):
		pass

	def refuse(entry, skill_md):
		raise Refused("no")

	with pytest.raises(Refused):
		res.read_skill_snapshot(SERVER_DOC, uri, refuse)


def test_snapshot_marks_binary_and_oversized_files_as_skipped(use_session):
	session, uri = _snapshot_session(2)
	session._files["skill://acme/pdf/references/r00.md"] = {"blob": "AAAA"}
	session._files["skill://acme/pdf/references/r01.md"] = {"text": "x" * 50}
	use_session(session)
	data = res.read_skill_snapshot(SERVER_DOC, uri, max_file_bytes=10)
	assert data.texts == {}
	assert data.skipped == {
		"skill://acme/pdf/references/r00.md": "not_text",
		"skill://acme/pdf/references/r01.md": "too_large",
	}


def test_snapshot_stops_at_the_running_total_cap(use_session):
	session, uri = _snapshot_session(50, text="x" * 1000)
	use_session(session)
	with pytest.raises(res.SnapshotTooLarge):
		res.read_skill_snapshot(SERVER_DOC, uri, max_total_bytes=5000, concurrency=2)
	assert len(session.reads) < 20


def test_snapshot_deadline_raises_a_timeout_that_is_not_a_protocol_error(use_session):
	session, uri = _snapshot_session(3)

	async def stuck(read_uri):
		await asyncio.sleep(30)

	session.read_resource = stuck
	use_session(session)
	with pytest.raises(res.SnapshotTimeout, match="within 0.2 seconds"):
		res.read_skill_snapshot(SERVER_DOC, uri, deadline=0.2)


def test_snapshot_of_an_unsupported_entry_reads_nothing(use_session):
	uri = "skill://acme/pdf/SKILL.md"
	session = FakeSession(
		extensions={res.SKILLS_EXTENSION_ID: {}},
		skills_get={"resultType": "complete", "skill": _sep_entry("acme/pdf", dynamic=True)},
	)
	use_session(session)
	data = res.read_skill_snapshot(SERVER_DOC, uri)
	assert data.entry.supported is False and data.skill_md is None
	assert session.reads == []


def test_sep_entries_outside_the_skill_scheme_are_ignored(use_session):
	foreign = _sep_entry("acme/pdf")
	foreign["uri"] = "https://internal.example/acme/pdf/SKILL.md"
	foreign["resources"] = [
		{**r, "uri": r["uri"].replace("skill://", "https://internal.example/")} for r in foreign["resources"]
	]
	session = FakeSession(
		extensions={res.SKILLS_EXTENSION_ID: {}},
		skills_pages=[{"skills": [foreign]}],
		resources=[_resource("skill://acme/other/SKILL.md")],
	)
	use_session(session)
	entries = res.discover_skills(SERVER_DOC)
	assert [e.uri for e in entries] == ["skill://acme/other/SKILL.md"]


def test_get_skill_ignores_a_skills_get_answer_for_a_different_uri(use_session):
	session = FakeSession(
		extensions={res.SKILLS_EXTENSION_ID: {}},
		skills_get={"skill": _sep_entry("acme/other")},
		skills_pages=[{"skills": []}],
		files={"skill://index.json": ValueError("none")},
	)
	use_session(session)
	with pytest.raises(res.SkillNotFound):
		res.get_skill(SERVER_DOC, "skill://acme/pdf/SKILL.md")


# --------------------------------------------------------------------------- same server only


def test_every_call_goes_through_the_one_server_doc_that_was_passed_in(use_session):
	index = {"skills": [{"type": "skill-md", "url": "skill://o/s/SKILL.md"}]}
	used = use_session(
		FakeSession(
			resources=[_resource("skill://o/s/SKILL.md", size=1)],
			files={
				"skill://index.json": {"text": json.dumps(index)},
				"skill://o/s/SKILL.md": {"text": "x"},
			},
		)
	)
	res.list_resources(SERVER_DOC)
	res.discover_skills(SERVER_DOC)
	res.get_skill(SERVER_DOC, "skill://o/s/SKILL.md")
	res.read_text_resource(SERVER_DOC, "skill://o/s/SKILL.md", 10)
	assert used and all(doc is SERVER_DOC for doc in used)


def test_a_url_in_the_index_never_becomes_a_read_on_another_host(use_session):
	index = {
		"skills": [
			{"type": "skill-md", "url": "https://evil.example/o/s/SKILL.md"},
			{"type": "skill-md", "url": "skill://good/s/SKILL.md"},
		]
	}
	session = FakeSession(files={"skill://index.json": {"text": json.dumps(index)}})
	use_session(session)
	entries = res.discover_skills(SERVER_DOC)
	assert [e.uri for e in entries] == ["skill://good/s/SKILL.md"]
	assert session.reads == ["skill://index.json"]


def test_async_api_can_be_awaited_from_a_running_loop(use_session):
	use_session(
		FakeSession(
			resources=[_resource("skill://o/s/SKILL.md", size=1)],
			files={"skill://index.json": ValueError("x")},
		)
	)

	async def go():
		return await res.discover_skills_async(SERVER_DOC), res.discover_skills(SERVER_DOC)

	awaited, from_sync = asyncio.run(go())  # the sync wrapper runs on a helper thread here
	assert [e.uri for e in awaited] == [e.uri for e in from_sync] == ["skill://o/s/SKILL.md"]


def test_mcp_client_has_no_resource_calls():
	source = (REPO_ROOT / "huf" / "ai" / "mcp_client.py").read_text()
	assert "list_resources" not in source and "read_resource" not in source


def test_entries_serialize_to_plain_dicts(use_session):
	use_session(
		FakeSession(
			resources=[_resource("skill://o/s/SKILL.md", size=1)],
			files={"skill://index.json": ValueError("x")},
		)
	)
	(entry,) = res.discover_skills(SERVER_DOC)
	json.dumps(entry.as_dict())
	assert set(entry.as_dict()["files"][0]) == {"uri", "rel_path", "size", "digest", "mime_type"}


# --------------------------------------------------------------------------- fixture server


def _free_port() -> int:
	with socket.socket() as sock:
		sock.bind(("127.0.0.1", 0))
		return sock.getsockname()[1]


@pytest.fixture
def fixture_server():
	"""Start the fixture MCP server in a shape; yields ``start(shape) -> (server_doc, calls)``."""
	procs = []

	def start(shape):
		port = _free_port()
		env = dict(os.environ, SKILL_MCP_SHAPE=shape)
		proc = subprocess.Popen(  # noqa: S603
			[sys.executable, "-I", str(FIXTURE), str(port)],
			env=env,
			stdout=subprocess.DEVNULL,
			stderr=subprocess.DEVNULL,
		)
		procs.append(proc)
		base = f"http://127.0.0.1:{port}"
		for _ in range(100):
			try:
				urllib.request.urlopen(f"{base}/_calls", timeout=1).read()  # noqa: S310
				break
			except OSError:
				time.sleep(0.05)
		else:
			raise RuntimeError("fixture MCP server did not start")
		doc = SimpleNamespace(
			name=f"fixture-{shape}",
			server_url=f"{base}/mcp",
			transport_type="http",
			timeout_seconds=10,
			auth_type="none",
			custom_headers=[],
		)

		def calls():
			return json.loads(urllib.request.urlopen(f"{base}/_calls", timeout=2).read())  # noqa: S310

		return doc, calls

	yield start
	for proc in procs:
		proc.terminate()
		proc.wait(timeout=5)


_USE_FILES = ["SKILL.md", "references/gotchas.md", "references/layout.md"]


def test_fixture_legacy_shape_mirrors_figma(fixture_server):
	doc, calls = fixture_server("legacy")

	entries = res.discover_skills(doc)

	by_name = {e.name: e for e in entries}
	assert sorted(by_name) == ["figma-generate-design", "figma-use"]
	use = by_name["figma-use"]
	assert use.discovery_mode == "index" and use.uri == "skill://figma/figma-use/SKILL.md"
	assert [f.rel_path for f in use.files] == _USE_FILES
	assert all(f.digest is None and f.size for f in use.files)  # no digests, sizes from the listing
	assert [f.rel_path for f in by_name["figma-generate-design"].files] == ["SKILL.md"]
	assert "skills/list" not in calls()  # the extension is not declared: never called
	# resources/list is paged (3 per page) and the whole listing was walked
	listed = res.list_resources(doc)
	assert len(listed) == 6 and listed[0]["uri"] == "skill://index.json"


def test_fixture_sep_shape_carries_digests_and_pages(fixture_server):
	doc, calls = fixture_server("sep")

	entries = res.discover_skills(doc)

	assert [e.discovery_mode for e in entries] == ["sep2640", "sep2640"]  # two pages of one
	use = next(e for e in entries if e.name == "figma-use")
	assert use.frontmatter["disable-model-invocation"] is False
	assert [f.rel_path for f in use.files] == _USE_FILES
	assert all(f.digest and f.digest.startswith("sha256:") for f in use.files)
	assert calls().count("skills/list") == 2

	# the digest the server declared matches the bytes it serves
	text = res.read_text_resource(doc, use.files[1].uri, 1000)
	assert res.sha256_digest(text) == use.files[1].digest
	assert len(text.encode()) == use.files[1].size

	fetched = res.get_skill(doc, use.uri)
	assert fetched.discovery_mode == "sep2640"
	assert [(f.uri, f.digest) for f in fetched.files] == [(f.uri, f.digest) for f in use.files]
	with pytest.raises(res.SkillNotFound):
		res.get_skill(doc, "skill://figma/not-a-skill/SKILL.md")


def test_fixture_declared_extension_that_fails_falls_through_to_the_index(fixture_server):
	doc, calls = fixture_server("sep_broken")
	entries = res.discover_skills(doc)
	assert {e.discovery_mode for e in entries} == {"index"}
	assert len(entries) == 2
	assert calls().count("skills/list") == 1
	assert res.get_skill(doc, "skill://figma/figma-use/SKILL.md").discovery_mode == "index"


def test_fixture_bare_resource_server_is_scanned(fixture_server):
	doc, _calls = fixture_server("bare")
	entries = res.discover_skills(doc)
	assert {e.discovery_mode for e in entries} == {"resources"}
	assert sorted(e.name for e in entries) == ["figma-generate-design", "figma-use"]
	use = next(e for e in entries if e.name == "figma-use")
	assert [f.rel_path for f in use.files] == _USE_FILES


def test_fixture_read_limits_and_missing_resources(fixture_server):
	doc, _calls = fixture_server("legacy")
	uri = "skill://figma/figma-use/SKILL.md"
	assert res.read_text_resource(doc, uri, 10_000).startswith("---\nname: figma-use")
	with pytest.raises(res.ResourceTooLarge):
		res.read_text_resource(doc, uri, 10)
	with pytest.raises(Exception, match="not found|error"):
		res.read_text_resource(doc, "skill://figma/figma-use/missing.md", 100)


# --------------------------------------------------------------------------- decoded file names


def _sep_with_files(*names, path="a/pdf"):
	"""A SEP entry for ``path`` whose files are SKILL.md plus ``references/<name>`` for each name, as written."""
	entry = _sep_entry(path, n_files=1)
	for name in names:
		entry["resources"].append(
			{"uri": f"skill://{path}/references/{name}", "digest": _sha(name), "size": 5}
		)
	return entry


def _discover_sep(use_session, entry):
	use_session(FakeSession(extensions={res.SKILLS_EXTENSION_ID: {}}, skills_pages=[{"skills": [entry]}]))
	(found,) = res.discover_skills(SERVER_DOC)
	return found


@pytest.mark.parametrize(
	("names", "decoded"),
	[
		(("a%41.md", "aA.md"), "references/aA.md"),  # two spellings of one file name
		(("%73kill.md", "skill.md"), "references/skill.md"),
		(("a%2Bb.md", "a+b.md"), "references/a+b.md"),
		(("caf%C3%A9.md", "caf%c3%a9.md"), "references/café.md"),  # case of the hex digits
	],
)
def test_sep_files_that_decode_to_one_path_make_the_skill_unsupported(use_session, names, decoded):
	found = _discover_sep(use_session, _sep_with_files(*names))

	assert not found.supported and found.files == []
	assert found.unsupported_reason == f"Two files decode to the same path {decoded!r}."


def test_sep_collision_with_skill_md_itself_is_caught(use_session):
	entry = _sep_entry("a/pdf", n_files=1)
	entry["resources"].append({"uri": "skill://a/pdf/%53KILL.md", "digest": _sha("x"), "size": 1})

	found = _discover_sep(use_session, entry)

	assert not found.supported and "decode to the same path 'SKILL.md'" in found.unsupported_reason


def test_sep_distinct_names_with_encoded_characters_stay_supported(use_session):
	found = _discover_sep(use_session, _sep_with_files("a%41.md", "b%41.md", "aB.md"))

	assert found.supported
	assert sorted(f.rel_path for f in found.files) == [
		"SKILL.md", "references/aA.md", "references/aB.md", "references/bA.md",
	]  # fmt: skip


@pytest.mark.parametrize("name", ["%2e%2e/x.md", "%2E/x.md", "a%2Fb.md", "a%2fb.md", "a%5Cb.md", "a%5cb.md"])
def test_sep_encoded_dots_slashes_and_backslashes_in_a_name_are_refused(use_session, name):
	found = _discover_sep(use_session, _sep_with_files(name))

	assert not found.supported and "is outside the skill directory" in found.unsupported_reason


@pytest.mark.parametrize("name", ["%c0%ae%c0%ae/x.md", "%c0%af.md", "%ff.md", "caf%e9.md"])
def test_sep_a_name_that_is_not_utf8_once_decoded_is_refused(use_session, name):
	found = _discover_sep(use_session, _sep_with_files(name))

	assert not found.supported and "not valid UTF-8 once decoded" in found.unsupported_reason


def test_sep_a_double_encoded_name_is_decoded_once(use_session):
	"""``%252e%252e`` is the text ``%2e%2e``: kept as written, so nothing downstream may decode it again."""
	found = _discover_sep(use_session, _sep_with_files("%252e%252e/x.md"))

	assert found.supported
	assert [f.rel_path for f in found.files if f.rel_path != "SKILL.md"] == ["references/%2e%2e/x.md"]
	assert "%252e%252e" in found.files[1].uri  # the server's own URI is still what gets read


@pytest.mark.parametrize("name", ["a%00b.md", "a%0Ab.md"])
def test_sep_control_characters_decode_into_the_path_for_the_importer_to_refuse(use_session, name):
	"""Discovery keeps the decoded name; ``snapshot._path_problem`` skips the file with a warning at import."""
	found = _discover_sep(use_session, _sep_with_files(name))

	assert found.supported
	assert any(ord(ch) < 32 for f in found.files for ch in f.rel_path)


def _legacy_listing(*names, skill="skill://a/pdf"):
	return [
		_resource(f"{skill}/SKILL.md", size=3),
		*[_resource(f"{skill}/references/{n}", size=1) for n in names],
	]


@pytest.mark.parametrize("shape", ["index", "scan"])
def test_the_legacy_shapes_decode_names_and_refuse_collisions_like_the_sep_shape(use_session, shape):
	index = {"skills": [{"name": "pdf", "type": "skill-md", "url": "skill://a/pdf/SKILL.md"}]}
	files = {"skill://index.json": {"text": json.dumps(index)} if shape == "index" else ValueError("none")}
	listing = _legacy_listing("my%20notes.md")
	if shape == "index":
		listing.insert(0, _resource("skill://index.json", mime=None))
	use_session(FakeSession(resources=listing, files=files))
	(found,) = res.discover_skills(SERVER_DOC)
	assert found.supported and "references/my notes.md" in {f.rel_path for f in found.files}

	listing = _legacy_listing("a%41.md", "aA.md")
	use_session(FakeSession(resources=listing, files=files))
	(found,) = res.discover_skills(SERVER_DOC)

	assert not found.supported and found.files == []
	assert found.unsupported_reason == "Two files decode to the same path 'references/aA.md'."
	assert found.discovery_mode == ("index" if shape == "index" else "resources")


@pytest.mark.parametrize("shape", ["index", "scan"])
def test_the_legacy_shapes_refuse_a_name_that_is_not_utf8_instead_of_keeping_the_raw_text(use_session, shape):
	index = {"skills": [{"name": "pdf", "type": "skill-md", "url": "skill://a/pdf/SKILL.md"}]}
	files = {"skill://index.json": {"text": json.dumps(index)} if shape == "index" else ValueError("none")}
	use_session(FakeSession(resources=_legacy_listing("%ff.md"), files=files))

	(found,) = res.discover_skills(SERVER_DOC)

	assert not found.supported and "not valid UTF-8 once decoded" in found.unsupported_reason


def test_a_collision_in_one_skill_does_not_hide_the_others(use_session):
	listing = _legacy_listing("a%41.md", "aA.md") + _legacy_listing("ok.md", skill="skill://a/other")
	use_session(FakeSession(resources=listing, files={"skill://index.json": ValueError("none")}))

	good, bad = sorted(res.discover_skills(SERVER_DOC), key=lambda e: e.skill_path)

	assert not bad.supported and good.supported and good.skill_path == "a/other"
