# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""No-site tests for reading skills from a server shaped like Frappe v16.64+ (``/api/v2/mcp``).

``fixtures/skill_mcp_server.py`` in its ``frappe`` shape copies what ``frappe/mcp/skills.py``
does: 50 skills a page behind a base64 cursor (a skill that fails validation takes a slot and is then
dropped), percent-encoded URIs, entries without ``mimeType``, an empty ``resources/list``, cache
fields only on revision 2026-07-28, ``-32602`` for unknown URIs and POST only. The live check against
a real Frappe is ``test_mcp_skill_frappe_live.py``. Run under mcp<2 as well as mcp>=2::

    <bench>/env/bin/python -I -B -m pytest huf/ai/tests/test_mcp_skill_frappe_shape.py
"""

import asyncio
import json
import os
import pathlib
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from importlib import metadata
from types import SimpleNamespace

import pytest

from huf.ai.mcp_support import failure_hints, loop_guard
from huf.ai.mcp_support import resources as res

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "skill_mcp_server.py"
# 1 skill in the "frappe" app, 60 generated + notes + parent + nested + binary in "fxapp" = 65 valid;
# fx-invalid is listed by the server's walk but dropped, so 66 URIs are paged and 65 entries arrive.
VALID_SKILLS = 65
NOTES = "skill://fxapp/fx-notes/SKILL.md"
MCP_MAJOR = int(metadata.version("mcp").split(".")[0])


def _free_port() -> int:
	with socket.socket() as sock:
		sock.bind(("127.0.0.1", 0))
		return sock.getsockname()[1]


@pytest.fixture
def frappe_server():
	"""``start(**env) -> (server_doc, base_url, calls)`` for a fixture server in the frappe shape."""
	procs = []

	def start(**extra_env):
		port = _free_port()
		env = dict(os.environ, SKILL_MCP_SHAPE="frappe", **extra_env)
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
			name="frappe-shape",
			server_url=f"{base}/api/v2/mcp",
			transport_type="http",
			timeout_seconds=10,
			auth_type="none",
			custom_headers=[],
		)

		def calls():
			return json.loads(urllib.request.urlopen(f"{base}/_calls", timeout=2).read())  # noqa: S310

		return doc, base, calls

	yield start
	for proc in procs:
		proc.terminate()
		proc.wait(timeout=5)


def _rpc(base, method, params=None, version=None):
	"""One raw JSON-RPC POST. Returns (HTTP status, response headers, parsed body or None)."""
	headers = {"Content-Type": "application/json", "Accept": "application/json"}
	if version:
		headers["MCP-Protocol-Version"] = version
	body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}).encode()
	request = urllib.request.Request(f"{base}/api/v2/mcp", data=body, headers=headers, method="POST")  # noqa: S310
	try:
		with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310
			return response.status, response.headers, json.loads(response.read())
	except urllib.error.HTTPError as exc:
		raw = exc.read()
		return exc.code, exc.headers, (json.loads(raw) if raw else None)


# --------------------------------------------------------------------------- catalog


def test_every_valid_skill_arrives_across_the_pages_and_the_invalid_one_does_not(frappe_server):
	doc, base, calls = frappe_server()

	entries = res.discover_skills(doc)

	# Assert totals across pages, never the length of one page: the invalid skill takes a slot on page 1.
	assert len(entries) == VALID_SKILLS and all(e.supported for e in entries)
	assert {e.discovery_mode for e in entries} == {"sep2640"}
	assert "fx-invalid" not in {e.name for e in entries}
	assert len({e.uri for e in entries}) == VALID_SKILLS
	assert calls().count("skills/list") == 2
	first = _rpc(base, "skills/list")[2]["result"]
	assert first["nextCursor"] and len(first["skills"]) < 50  # a short page that is not the last


def test_listed_digests_and_sizes_match_what_the_server_serves(frappe_server):
	doc, _base, _calls = frappe_server()
	entries = {e.name: e for e in res.discover_skills(doc)}

	for name in ("studio-app-building", "fx-skill-000", "fx-parent"):
		entry = entries[name]
		assert entry.uri in {f.uri for f in entry.files}  # SKILL.md is listed too
		assert all(f.digest and f.digest.startswith("sha256:") and f.size for f in entry.files)
		data = res.read_skill_snapshot(doc, entry.uri)
		assert set(data.texts) == {f.uri for f in entry.files if f.uri != entry.uri}
		for item in entry.files:
			text = data.skill_md if item.uri == entry.uri else data.texts[item.uri]
			assert res.sha256_digest(text) == item.digest and len(text.encode()) == item.size


def test_percent_encoded_file_names_are_decoded_but_read_by_their_encoded_uri(frappe_server):
	doc, _base, _calls = frappe_server()
	notes = next(e for e in res.discover_skills(doc) if e.uri == NOTES)

	assert sorted(f.rel_path for f in notes.files) == [
		"SKILL.md",
		"references/café.md",
		"references/my notes.md",
	]
	spaced = next(f for f in notes.files if f.rel_path == "references/my notes.md")
	assert spaced.uri == "skill://fxapp/fx-notes/references/my%20notes.md"
	assert res.read_text_resource(doc, spaced.uri, 1000) == "# My notes\n"


def test_a_nested_skill_is_listed_on_its_own_and_inside_its_parent(frappe_server):
	doc, _base, _calls = frappe_server()
	entries = {e.name: e for e in res.discover_skills(doc)}

	parent, nested = entries["fx-parent"], entries["fx-nested"]
	assert nested.skill_path == "fxapp/fx-parent/skills/fx-nested"
	assert sorted(f.rel_path for f in nested.files) == ["SKILL.md"]
	assert "skills/fx-nested/SKILL.md" in {
		f.rel_path for f in parent.files
	}  # a parent lists everything below it


def test_a_file_that_is_not_utf8_comes_back_as_a_blob_and_is_refused_as_text(frappe_server):
	doc, _base, _calls = frappe_server()
	binary = next(e for e in res.discover_skills(doc) if e.name == "fx-binary")

	assert {f.rel_path for f in binary.files} == {
		"SKILL.md",
		"assets/logo.png",
		"references/latin1.md",
		"references/ok.md",
	}
	with pytest.raises(res.NotTextResource):
		res.read_text_resource(doc, "skill://fxapp/fx-binary/references/latin1.md", 1000)
	data = res.read_skill_snapshot(doc, binary.uri)
	assert data.skipped == {
		"skill://fxapp/fx-binary/references/latin1.md": "not_text",
		"skill://fxapp/fx-binary/assets/logo.png": "not_text",
	}
	assert set(data.texts) == {"skill://fxapp/fx-binary/references/ok.md"}


def test_get_skill_answers_for_a_listed_skill_and_refuses_an_unknown_one(frappe_server):
	doc, base, _calls = frappe_server()

	found = res.get_skill(doc, NOTES)
	assert found.supported and found.discovery_mode == "sep2640"
	with pytest.raises(res.SkillNotFound):
		res.get_skill(doc, "skill://fxapp/no-such-skill/SKILL.md")
	status, _headers, body = _rpc(base, "skills/get", {"uri": "skill://fxapp/no-such-skill/SKILL.md"})
	assert status == 400 and body["error"]["code"] == -32602  # Frappe puts JSON-RPC errors on HTTP 400
	# not the canonical encoding of an existing file: also -32602
	_status, _h, body = _rpc(base, "resources/read", {"uri": "skill://fxapp/fx-notes/references/my notes.md"})
	assert body["error"]["code"] == -32602


def test_the_extension_is_declared_with_directory_read_and_resources_list_is_empty(frappe_server):
	_doc, base, _calls = frappe_server()

	caps = _rpc(base, "initialize", {"protocolVersion": "2025-11-25"})[2]["result"]["capabilities"]
	assert caps["extensions"] == {res.SKILLS_EXTENSION_ID: {"directoryRead": True}}
	assert caps["resources"] == {} and caps["tools"] == {"listChanged": False}
	assert _rpc(base, "resources/list")[2]["result"]["resources"] == []
	listing = _rpc(base, "resources/directory/read", {"uri": "skill://fxapp/fx-notes/references"})[2]
	assert [r["name"] for r in listing["result"]["resources"]] == ["café.md", "my notes.md"]


# --------------------------------------------------------------------------- protocol revisions


def test_cache_fields_appear_only_on_the_latest_revision(frappe_server):
	_doc, base, _calls = frappe_server()
	read = {"uri": NOTES}

	for method, params in (("skills/list", {}), ("skills/get", read), ("resources/read", read)):
		legacy = _rpc(base, method, params)[2]["result"]  # no header means legacy
		explicit = _rpc(base, method, params, version="2025-11-25")[2]["result"]
		latest = _rpc(base, method, params, version="2026-07-28")[2]["result"]
		assert "ttlMs" not in legacy and "cacheScope" not in legacy, method
		assert "ttlMs" not in explicit and "cacheScope" not in explicit, method
		assert latest["ttlMs"] == 300000 and latest["cacheScope"] == "private", method


def test_an_unsupported_protocol_version_is_http_400_with_code_32022(frappe_server):
	_doc, base, _calls = frappe_server()

	status, _headers, body = _rpc(base, "skills/list", version="2024-11-05")

	assert status == 400 and body["error"]["code"] == -32022
	assert body["error"]["data"] == {"supported": ["2026-07-28", "2025-11-25"], "requested": "2024-11-05"}


def test_get_is_method_not_allowed(frappe_server):
	_doc, base, _calls = frappe_server()

	with pytest.raises(urllib.error.HTTPError) as caught:
		urllib.request.urlopen(f"{base}/api/v2/mcp", timeout=5)  # noqa: S310
	assert caught.value.code == 405


# --------------------------------------------------------------------------- client behaviour


def test_a_declared_size_the_read_does_not_match_is_a_verification_failure(frappe_server):
	doc, _base, _calls = frappe_server(SKILL_MCP_LIE_SIZE="1")

	with pytest.raises(res.SizeMismatch, match=r"my%20notes\.md is 11 bytes, but the server declared 12"):
		res.read_skill_snapshot(doc, NOTES)


def test_a_failing_skills_list_is_reported_when_nothing_else_finds_skills(frappe_server):
	"""mcp>=2 hands over the JSON-RPC error and discovery names it. mcp<2 loses the session on the
	HTTP 400 (see SESSION_ENDED_MESSAGE); the admin still gets an error, never an empty list."""
	doc, _base, _calls = frappe_server(SKILL_MCP_BREAK_LIST="1")

	with pytest.raises(res.SkillDiscoveryError) as caught:
		res.discover_skills(doc)

	if MCP_MAJOR >= 2:
		assert "declares the skills extension, but skills/list failed" in str(caught.value)
		assert "Method not found" in str(caught.value)
	else:
		assert "HTTP 400" in str(caught.value) or str(caught.value) == res.SESSION_ENDED_MESSAGE


@pytest.mark.parametrize(
	("fail", "expected"),
	[("401", "HTTP 401"), ("403", "HTTP 403"), ("404", "HTTP 404"), ("406", "HTTP 406")],
)
def test_http_failures_become_readable_discovery_errors(frappe_server, fail, expected):
	doc, _base, _calls = frappe_server(SKILL_MCP_FAIL=fail)

	with pytest.raises(res.SkillDiscoveryError) as caught:
		res.discover_skills(doc)

	assert expected in str(caught.value)


def test_a_refused_protocol_version_is_named_when_the_sdk_shows_the_error(frappe_server):
	"""mcp>=2 hands the JSON-RPC error over, so the hint names -32022. mcp<2 loses the body of a 400
	that arrives mid-session (the stream just closes); there the failure stays an error, unexplained."""
	doc, _base, _calls = frappe_server(SKILL_MCP_FAIL="version")

	if MCP_MAJOR >= 2:
		with pytest.raises(res.SkillDiscoveryError, match=r"error -32022.*2026-07-28, 2025-11-25"):
			res.discover_skills(doc)
	else:
		with pytest.raises(Exception):
			res.discover_skills(doc)


def test_a_400_without_a_body_gets_a_generic_hint_that_does_not_guess_the_cause(frappe_server):
	"""What mcp<2 reports for a refused request is an HTTPStatusError without its body."""
	doc, _base, _calls = frappe_server()
	error = Exception("Client error '400 Bad Request'")
	error.response = SimpleNamespace(status_code=400)

	hint = asyncio.run(failure_hints.explain_failure(doc, error))

	assert "HTTP 400" in hint and "update the mcp package" in hint


def test_a_server_that_loses_the_session_on_skills_get_is_asked_again_with_skills_list(frappe_server):
	"""Frappe answers -32602 with HTTP 400. mcp>=2 reads the JSON-RPC body; mcp<2 loses the session.
	Either way an unknown URI is "not found", never a crash, and a known one is still found."""
	doc, _base, calls = frappe_server()

	with pytest.raises(res.SkillNotFound):
		res.get_skill(doc, "skill://fxapp/gone/SKILL.md")
	assert res.get_skill(doc, NOTES).name == "fx-notes"
	assert "skills/get" in calls()


def test_a_snapshot_of_an_unknown_skill_is_not_found_too(frappe_server):
	doc, _base, _calls = frappe_server()

	with pytest.raises(res.SkillNotFound):
		res.read_skill_snapshot(doc, "skill://fxapp/gone/SKILL.md")


def test_an_error_the_server_does_not_explain_is_left_alone(frappe_server):
	doc, _base, _calls = frappe_server()

	assert asyncio.run(failure_hints.explain_failure(doc, RuntimeError("boom"))) is None


# --------------------------------------------------------------------------- loop guard


@pytest.mark.parametrize(
	("url", "own"),
	[
		("https://mysite.example.com/api/v2/mcp", True),
		("https://MySite.example.com:8443/api/v2/mcp/", True),
		("https://mysite.example.com/huf/api/v1/mcp", True),
		("https://other.example.com/api/v2/mcp", False),
		("https://mysite.example.com/mcp", False),
		("https://mysite.example.com/api/v2/mcp/extra", False),
		("", False),
	],
)
def test_the_loop_guard_matches_this_sites_own_mcp_endpoints(monkeypatch, url, own):
	monkeypatch.setattr(loop_guard, "_own_hosts", lambda: {"mysite.example.com"})

	assert loop_guard.is_own_mcp_endpoint(url) is own


def test_discovery_refuses_this_sites_own_endpoint_without_opening_a_session(monkeypatch):
	monkeypatch.setattr(loop_guard, "_own_hosts", lambda: {"mysite.example.com"})
	opened = []

	async def fake_execute(server_doc, operation, idempotent=True):
		opened.append(server_doc)

	monkeypatch.setattr(res, "execute_with_mcp_session", fake_execute)
	doc = SimpleNamespace(name="self", server_url="https://mysite.example.com/huf/api/v1/mcp")

	for call in (res.discover_skills, lambda d: res.get_skill(d, NOTES), lambda d: res.list_resources(d)):
		with pytest.raises(res.SkillDiscoveryError, match="own MCP endpoint"):
			call(doc)
	assert opened == []
