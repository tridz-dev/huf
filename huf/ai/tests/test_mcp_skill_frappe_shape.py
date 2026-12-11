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
import base64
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
REAL_OWN_HOSTS = loop_guard._own_hosts  # the autouse fixture below replaces the module attribute
MCP_MAJOR = int(metadata.version("mcp").split(".")[0])


def _free_port() -> int:
	with socket.socket() as sock:
		sock.bind(("127.0.0.1", 0))
		return sock.getsockname()[1]


@pytest.fixture(autouse=True)
def _outside_any_site(monkeypatch):
	"""The fixture servers listen on 127.0.0.1/api/v2/mcp; the loop guard only judges inside a site."""
	monkeypatch.setattr(loop_guard, "_own_hosts", lambda: set())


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


LATEST = "2026-07-28"
META_VERSION = "io.modelcontextprotocol/protocolVersion"
META_CAPABILITIES = "io.modelcontextprotocol/clientCapabilities"
META_SERVER = "io.modelcontextprotocol/serverInfo"
CLIENT = {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}


def _call(base, request):
	try:
		with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310
			return response.status, response.headers, json.loads(response.read() or b"null")
	except urllib.error.HTTPError as exc:
		raw = exc.read()
		return exc.code, exc.headers, (json.loads(raw) if raw else None)


def _rpc(base, method, params=None, version=None, headers=None, meta=True):
	"""One raw JSON-RPC POST. Returns (HTTP status, response headers, parsed body or None).

	For ``2026-07-28`` the request carries what ``transport.py`` demands (``_meta`` with the version and
	the client capabilities, ``Mcp-Method``, ``Mcp-Name``) unless ``meta=False``; ``headers`` are added last.
	"""
	params = dict(params or {})
	sent = {"Content-Type": "application/json", "Accept": "application/json"}
	if version:
		sent["MCP-Protocol-Version"] = version
	if version == LATEST and meta:
		params["_meta"] = {META_VERSION: LATEST, META_CAPABILITIES: {}}
		sent["Mcp-Method"] = method
		if method == "resources/read":
			sent["Mcp-Name"] = params["uri"]
	sent.update(headers or {})
	body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
	return _call(base, urllib.request.Request(f"{base}/api/v2/mcp", data=body, headers=sent, method="POST"))  # noqa: S310


def _post_raw(base, raw: bytes):
	headers = {"Content-Type": "application/json", "Accept": "application/json"}
	return _call(base, urllib.request.Request(f"{base}/api/v2/mcp", data=raw, headers=headers, method="POST"))  # noqa: S310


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

	caps = _rpc(base, "initialize", CLIENT)[2]["result"]["capabilities"]
	assert caps["extensions"] == {res.SKILLS_EXTENSION_ID: {"directoryRead": True}}
	assert caps["resources"] == {} and caps["tools"] == {"listChanged": False}
	assert _rpc(base, "resources/list")[2]["result"]["resources"] == []
	listing = _rpc(base, "resources/directory/read", {"uri": "skill://fxapp/fx-notes/references"})[2]
	assert [r["name"] for r in listing["result"]["resources"]] == ["café.md", "my notes.md"]
	assert {r["mimeType"] for r in listing["result"]["resources"]} == {"text/markdown"}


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


def test_get_is_method_not_allowed_with_an_allow_header_and_a_json_rpc_body(frappe_server):
	_doc, base, _calls = frappe_server()

	with pytest.raises(urllib.error.HTTPError) as caught:
		urllib.request.urlopen(f"{base}/api/v2/mcp", timeout=5)  # noqa: S310
	assert caught.value.code == 405 and caught.value.headers["Allow"] == "POST"
	assert json.loads(caught.value.read()) == {
		"jsonrpc": "2.0",
		"error": {"code": -32600, "message": "Only POST is supported"},
		"id": None,
	}


def test_an_unknown_method_is_http_404(frappe_server):
	"""Frappe: ``McpError(METHOD_NOT_FOUND, "Unknown MCP method: ...", status=404)``. mcp<2 reads any 404 as
	a lost session and Huf's hint for a 404 is "turn on Enable MCP", so the status matters."""
	_doc, base, _calls = frappe_server()

	status, _h, body = _rpc(base, "tools/nope")

	assert status == 404
	assert body["error"] == {"code": -32601, "message": "Unknown MCP method: tools/nope"}


@pytest.mark.parametrize("fail", ["401", "403", "406"])
def test_the_http_gates_answer_with_a_json_rpc_body(frappe_server, fail):
	_doc, base, _calls = frappe_server(SKILL_MCP_FAIL=fail)
	messages = {
		"401": "Authentication required",
		"403": "Your roles do not allow MCP access",
		"406": "Accept must allow application/json",
	}

	status, _h, body = _rpc(base, "skills/list")

	assert status == int(fail)
	assert body["error"] == {"code": -32600, "message": messages[fail]} and body["id"] is None


def test_a_disabled_mcp_endpoint_is_a_plain_404_without_a_json_rpc_body(frappe_server):
	_doc, base, _calls = frappe_server(SKILL_MCP_FAIL="404")

	assert _rpc(base, "skills/list")[::2] == (404, None)


def test_an_empty_protocol_version_header_is_the_legacy_revision(frappe_server):
	"""``if not version`` in ``request_version``: empty counts as absent, not as an unsupported version."""
	_doc, base, _calls = frappe_server()

	status, _h, body = _rpc(base, "skills/list", headers={"MCP-Protocol-Version": ""})

	assert status == 200 and "ttlMs" not in body["result"] and "resultType" not in body["result"]


def test_the_pagination_cursor_is_scoped_to_skills_list(frappe_server):
	_doc, base, _calls = frappe_server()
	first = _rpc(base, "skills/list")[2]["result"]

	scope, after = base64.b64decode(first["nextCursor"]).decode().split("\n", 1)

	assert scope == "skills/list" and after.startswith("skill://")
	wrong = base64.b64encode(f"skills\n{after}".encode()).decode()
	status, _h, body = _rpc(base, "skills/list", {"cursor": wrong})
	assert status == 400 and body["error"] == {"code": -32602, "message": "Invalid pagination cursor"}
	assert _rpc(base, "skills/list", {"cursor": first["nextCursor"]})[0] == 200


def test_the_latest_revision_adds_result_type_and_server_info(frappe_server):
	_doc, base, _calls = frappe_server()

	latest = _rpc(base, "skills/list", version=LATEST)[2]["result"]
	legacy = _rpc(base, "skills/list", version="2025-11-25")[2]["result"]

	assert latest["resultType"] == "complete"
	assert latest["_meta"][META_SERVER] == {"name": "frappe_fixture", "version": "16.64.0"}
	assert "resultType" not in legacy and "_meta" not in legacy


@pytest.mark.parametrize(
	("kwargs", "code"),
	[
		({"meta": False}, -32020),  # no _meta: the header cannot be matched against it
		({"headers": {"Mcp-Method": "skills/get"}}, -32020),
	],
)
def test_a_latest_revision_request_is_validated_like_frappe_does(frappe_server, kwargs, code):
	_doc, base, _calls = frappe_server()

	status, _h, body = _rpc(base, "skills/list", version=LATEST, **kwargs)

	assert status == 400 and body["error"]["code"] == code
	assert "id" in body  # the request had one


def test_a_latest_revision_read_must_name_its_uri_in_a_header_and_declare_client_capabilities(frappe_server):
	_doc, base, _calls = frappe_server()
	read = {"uri": NOTES}

	assert _rpc(base, "resources/read", read, version=LATEST)[0] == 200
	status, _h, body = _rpc(base, "resources/read", read, version=LATEST, headers={"Mcp-Name": "skill://x"})
	assert status == 400 and body["error"] == {"code": -32020, "message": "Mcp-Name header must match uri"}
	no_caps = {"_meta": {META_VERSION: LATEST}}
	status, _h, body = _rpc(
		base,
		"skills/list",
		no_caps,
		version=LATEST,
		meta=False,
		headers={
			"MCP-Protocol-Version": LATEST,
			"Mcp-Method": "skills/list",
		},
	)
	assert status == 400 and body["error"]["code"] == -32602


def test_a_latest_meta_without_the_header_is_refused_with_32020(frappe_server):
	_doc, base, _calls = frappe_server()
	params = {"_meta": {META_VERSION: LATEST, META_CAPABILITIES: {}}}

	status, _h, body = _rpc(base, "skills/list", params)

	assert status == 400
	assert body["error"] == {"code": -32020, "message": "MCP-Protocol-Version header is required"}


def test_a_body_that_is_not_json_rpc_is_refused(frappe_server):
	_doc, base, _calls = frappe_server()

	assert _post_raw(base, b"{nope")[2]["error"]["code"] == -32700
	status, _h, body = _post_raw(base, b'{"jsonrpc": "1.0", "method": "ping", "id": 1}')
	assert status == 400 and body["error"]["code"] == -32600


def test_initialize_answers_with_server_instructions_and_checks_its_parameters(frappe_server):
	_doc, base, _calls = frappe_server()

	result = _rpc(base, "initialize", CLIENT)[2]["result"]

	assert result["protocolVersion"] == "2025-11-25" and result["instructions"].startswith("This is a Frappe")
	assert result["serverInfo"] == {"name": "frappe_fixture", "version": "16.64.0"}
	status, _h, body = _rpc(base, "initialize", {"protocolVersion": "2025-11-25"})
	assert status == 400 and body["error"]["code"] == -32602
	assert _rpc(base, "initialize", CLIENT, version=LATEST)[0] == 404  # not available on the latest revision


@pytest.mark.parametrize(
	("method", "uri", "message"),
	[
		("skills/get", "skill://fxapp/fx-notes/references/ref.md", "Expected a skill's SKILL.md URI"),
		(
			"skills/get",
			"skill://fxapp/fx-invalid/SKILL.md",
			"Invalid app skill: skill name must match its directory",
		),
		("skills/get", "skill://fxapp/gone/SKILL.md", "Unknown skill resource"),
		("skills/get", "skill://nope/x/SKILL.md", "Invalid skill URI"),
		("skills/get", "skill://fxapp/a/../SKILL.md", "Invalid skill URI"),
		("skills/get", "skill://fxapp/fx-notes/SKILL.md?x=1", "Invalid skill URI"),
		("skills/get", "skill://fxapp/fx%2Dnotes/SKILL.md", "Skill URI must use its canonical encoding"),
		("resources/read", "skill://fxapp/fx-notes/references/.secret.md", "Unknown skill resource"),
		("resources/read", "skill://fxapp/fx-notes/nope.md", "Unknown skill resource"),
		("resources/directory/read", "skill://fxapp/fx-notes/nope", "Unknown skill directory"),
	],
)
def test_the_errors_for_a_bad_skill_uri_carry_the_texts_frappe_uses(frappe_server, method, uri, message):
	_doc, base, _calls = frappe_server()

	status, _h, body = _rpc(base, method, {"uri": uri})

	assert status == 400 and body["error"] == {"code": -32602, "message": message}
	assert _rpc(base, method, {})[2]["error"]["message"] == "A skill URI is required"


def test_mime_types_come_from_the_file_name_and_directories_are_listed_with_inode_directory(frappe_server):
	_doc, base, _calls = frappe_server()
	png = "skill://fxapp/fx-binary/assets/logo.png"

	row = _rpc(base, "resources/read", {"uri": png})[2]["result"]["contents"][0]
	assert row["mimeType"] == "image/png" and row["blob"]
	row = _rpc(base, "resources/read", {"uri": "skill://fxapp/fx-binary/references/ok.md"})[2]["result"]
	assert row["contents"][0]["mimeType"] == "text/markdown"
	listing = _rpc(base, "resources/directory/read", {"uri": "skill://fxapp/fx-binary"})[2]["result"]
	assert {(r["name"], r["mimeType"]) for r in listing["resources"]} == {
		("fx-binary", "text/markdown"),  # a SKILL.md is named after the skill, as Frappe does
		("assets", "inode/directory"),
		("references", "inode/directory"),
	}
	assert next(r for r in listing["resources"] if r["name"] == "fx-binary")["uri"].endswith("/SKILL.md")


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
		assert "Unknown MCP method: skills/list" in str(caught.value)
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
		# The probe's own initialize succeeds (only later requests are refused), so there is no server text
		# to quote: the lost session is reported as such, with the one message that says what to do.
		with pytest.raises(res.SessionLost) as caught:
			res.discover_skills(doc)
		assert str(caught.value) == res.SESSION_ENDED_MESSAGE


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
	seen = calls()
	assert "skills/get" in seen
	# After the failed skills/get discovery walks the list. mcp<2 lost the session on the HTTP 400, so
	# that happens in a new session (a second ``initialize`` in between); mcp>=2 reads the -32602 and
	# stays in the one it has.
	first_get = seen.index("skills/get")
	between = seen[first_get : seen.index("skills/list", first_get)]
	assert ("initialize" in between) is (MCP_MAJOR < 2)


def _retry_probe(monkeypatch, outcomes):
	"""Run ``_with_get_fallback`` over ``outcomes`` (one per ``_call``: an exception to raise or a value)."""
	uses, pending = [], list(outcomes)

	async def fake_call(server_doc, operation):
		uses.append(operation)
		outcome = pending.pop(0)
		if isinstance(outcome, Exception):
			raise outcome
		return outcome

	monkeypatch.setattr(res, "_call", fake_call)
	return uses, lambda: asyncio.run(
		res._with_get_fallback(SimpleNamespace(name="s"), lambda use_get: use_get)
	)


def test_a_lost_session_is_retried_once_in_a_new_session_without_skills_get(monkeypatch):
	"""Independent of the installed SDK: the retry is what mcp<2 needs and mcp>=2 never triggers."""
	uses, run = _retry_probe(monkeypatch, [res.SessionLost("gone"), "second session"])

	assert run() == "second session"
	assert uses == [True, False]  # first with skills/get allowed, then without


def test_a_session_lost_twice_is_not_retried_again(monkeypatch):
	uses, run = _retry_probe(monkeypatch, [res.SessionLost("one"), res.SessionLost("two"), "never"])

	with pytest.raises(res.SessionLost, match="two"):
		run()
	assert uses == [True, False]


def test_an_error_that_is_not_a_lost_session_is_not_retried(monkeypatch):
	uses, run = _retry_probe(monkeypatch, [res.SkillNotFound("gone"), "never"])

	with pytest.raises(res.SkillNotFound):
		run()
	assert uses == [True]


def test_a_snapshot_of_an_unknown_skill_is_not_found_too(frappe_server):
	doc, _base, _calls = frappe_server()

	with pytest.raises(res.SkillNotFound):
		res.read_skill_snapshot(doc, "skill://fxapp/gone/SKILL.md")


def test_an_error_the_server_does_not_explain_is_left_alone(frappe_server):
	doc, _base, _calls = frappe_server()

	assert asyncio.run(failure_hints.explain_failure(doc, RuntimeError("boom"))) is None


# --------------------------------------------------------------------------- loop guard


OWN = "skillsrv.localhost"  # this site; the guard compares names, ignoring the port


@pytest.fixture
def own_site(monkeypatch):
	monkeypatch.setattr(loop_guard, "_own_hosts", lambda: {OWN})


@pytest.mark.usefixtures("own_site")
@pytest.mark.parametrize(
	"url",
	[
		f"http://{OWN}:8570/api/v2/mcp",
		f"http://{OWN}:8570/api/v2/mcp/",
		f"http://{OWN}:8570/huf/api/v1/mcp",
		f"https://{OWN.upper()}:8443/API/V2/MCP/",  # host and path case
		"HTTP://SkillSrv.Localhost:80/Huf/Api/V1/Mcp/",
		f"http://user:pw@{OWN}/api/v2/mcp?x=1#frag",  # userinfo, query, fragment
		f"http://{OWN}//api/v2/mcp",  # duplicate slashes
		f"http://{OWN}/api//v2///mcp",
		f"http://{OWN}./api/v2/mcp",  # trailing dot on the host
		f"http://{OWN}.:8570/huf/api/v1/mcp/",
		f"http://{OWN}/api/v2/./mcp",  # dot-segments, which httpx folds before sending
		f"http://{OWN}/api/./v2/./mcp",
		f"http://{OWN}/api/v2/x/../mcp",
		f"http://{OWN}/api/v2/x/y/../../mcp",
		f"http://{OWN}/huf/../api/v2/mcp",
		f"http://{OWN}/api/v2/%6dcp",  # percent-encoded letters, which the server decodes
		f"http://{OWN}/%61pi/v2/mcp",
		f"http://{OWN}/api/v2/%4D%43%50",
		f"http://{OWN}/api/v2/%2e/mcp",  # encoded dot-segments
		f"http://{OWN}/api/v2/%2E%2E/v2/mcp",
		f"http://{OWN}/api%2Fv2%2Fmcp",
		f"http://{OWN}/api/v2/mcp;a=b",  # path parameters
		f"http://{OWN}/api;x=1/v2/mcp",
		"http://127.0.0.1:8570/api/v2/mcp",  # a literal loopback address cannot be told from this site
		"http://127.0.0.1/huf/api/v1/mcp",
		"http://127.1.2.3:9/api/v2/mcp",
		"http://localhost:8570/api/v2/mcp",
		"http://LOCALHOST./api/v2/mcp",
		"http://[::1]:8570/api/v2/mcp",
		"http://[0:0:0:0:0:0:0:1]/api/v2/mcp",
		"http://[::ffff:127.0.0.1]:8570/api/v2/mcp",
		"http://0.0.0.0:8570/api/v2/mcp",
		"http://2130706433:8570/api/v2/mcp",  # 127.0.0.1 as one number
		"http://0x7f.1/api/v2/mcp",
		"http://127.1/api/v2/mcp",
		"http://127.0.0.1:8570/api/v2/./%6dcp",  # an alias and a path trick together
	],
)
def test_the_loop_guard_catches_every_spelling_of_this_sites_own_endpoint(url):
	assert loop_guard.is_own_mcp_endpoint(url) is True


@pytest.mark.usefixtures("own_site")
@pytest.mark.parametrize(
	"url",
	[
		"http://skillsfx.localhost:8570/api/v2/mcp",  # another site on the same bench and port
		"http://other.localhost/huf/api/v1/mcp",
		f"http://{OWN}.evil.com/api/v2/mcp",  # shares a prefix, is another host
		f"http://evil-{OWN}/api/v2/mcp",
		f"http://sub.{OWN}/api/v2/mcp",
		f"http://{OWN[:-1]}/api/v2/mcp",
		"http://other.example.com:8570/api/v2/mcp",  # another host on this site's port
		"http://10.0.0.5:8570/api/v2/mcp",  # a private address is not a loopback address
		"http://192.168.1.10/api/v2/mcp",
		"http://[2001:db8::1]/api/v2/mcp",
		"http://128.0.0.1/api/v2/mcp",  # just outside 127.0.0.0/8
		"http://1270.0.0.1/api/v2/mcp",
		"http://localhost.example.com/api/v2/mcp",
		"http://notlocalhost/api/v2/mcp",
		f"http://{OWN}/mcp",  # other paths on this host
		f"http://{OWN}/api/v2/mcp/extra",
		f"http://{OWN}/api/v2/mcpx",
		f"http://{OWN}/api/v2/mcp%2Fextra",
		f"http://{OWN}/api/v2/x/../../mcp",
		f"http://{OWN}/api/v1/mcp",
		f"http://{OWN}/%2e%2e/api/v2/mcp/..",
		"http://127.0.0.1:8570/api/v2/tools",
		f"http://{OWN}/x?next=/api/v2/mcp",  # the endpoint only in the query
		f"http://{OWN}/x#/api/v2/mcp",
		"",
		"not a url",
		"http://[::1/api/v2/mcp",  # unparsable: the connection fails on its own
		"http://host:notaport/api/v2/mcp",
	],
)
def test_the_loop_guard_leaves_other_sites_hosts_and_paths_alone(url):
	"""Another ``*.localhost`` site on the same bench and port is a legitimate source of skills."""
	assert loop_guard.is_own_mcp_endpoint(url) is False


def test_the_guard_does_nothing_outside_a_site(monkeypatch):
	"""No site, no own endpoint: the fixture tests start their servers on 127.0.0.1/api/v2/mcp."""
	monkeypatch.setattr(loop_guard, "_own_hosts", lambda: set())

	assert not loop_guard.is_own_mcp_endpoint("http://127.0.0.1:8570/api/v2/mcp")
	assert not loop_guard.is_own_mcp_endpoint("http://localhost/api/v2/mcp")


def test_every_name_the_site_answers_to_is_own(monkeypatch):
	monkeypatch.setattr(loop_guard, "_own_hosts", lambda: {"mysite.example.com", "xn--bcher-kva.example"})

	for host in (
		"mysite.example.com.",
		"MySite.Example.com:8443",
		"b\u00fccher.example",
		"XN--BCHER-KVA.example",
	):
		assert loop_guard.is_own_mcp_endpoint(f"https://{host}/api/v2/mcp"), host
	assert not loop_guard.is_own_mcp_endpoint("https://mysite.example.org/api/v2/mcp")


def test_the_own_hosts_come_from_the_site_the_config_and_the_request(monkeypatch):
	import frappe

	monkeypatch.setattr(frappe, "local", SimpleNamespace(site="Site.Localhost"), raising=False)
	monkeypatch.setattr(frappe, "conf", {"host_name": "https://Public.Example.com:8443"}, raising=False)
	monkeypatch.setattr(frappe, "request", SimpleNamespace(host="proxy.example.net:80"), raising=False)

	assert REAL_OWN_HOSTS() == {"site.localhost", "public.example.com", "proxy.example.net"}


def test_a_loopback_refusal_tells_the_admin_to_use_the_other_servers_host_name(monkeypatch):
	monkeypatch.setattr(loop_guard, "_own_hosts", lambda: {OWN})

	with pytest.raises(res.SkillDiscoveryError, match=r"loopback address.*other server's own host name"):
		loop_guard.check_not_own_endpoint(SimpleNamespace(server_url="http://127.0.0.1:8001/api/v2/mcp"))
	with pytest.raises(res.SkillDiscoveryError) as caught:
		loop_guard.check_not_own_endpoint(SimpleNamespace(server_url=f"http://{OWN}/api/v2/mcp"))
	assert "loopback" not in str(caught.value)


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
