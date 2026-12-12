# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Reads skills from a REAL Frappe v16.64+ MCP server. Skipped unless both variables are set:

``HUF_FRAPPE_MCP_URL``        the endpoint, for example ``http://mysite.localhost:8000/api/v2/mcp``
``HUF_FRAPPE_MCP_AUTH_FILE``  a file holding the ``Authorization`` header value (``token key:secret`` or
                              ``Bearer <oauth token>``), either as its only line or as a line
                              ``PROBE_AUTH_HEADER=...``. Keep it outside the repository.

The server needs a user with the System User role (or one in System Settings "Additional MCP
Roles") and Enable MCP on. These tests run against whatever is installed there: the ``frappe``
app's own ``studio-app-building`` skill is always checked. If the throwaway ``skillsfixture`` app
is installed too (60 generated skills, ``fx-notes``, ``fx-parent`` with a nested skill,
``fx-binary``, one invalid skill) the pagination and edge cases are checked as well. Run under
mcp<2 and mcp>=2::

    HUF_FRAPPE_MCP_URL=... HUF_FRAPPE_MCP_AUTH_FILE=... <bench>/env/bin/python -I -B -m pytest \
        huf/ai/tests/test_mcp_skill_frappe_live.py
"""

import json
import os
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest

from huf.ai.mcp_support import resources as res

URL = os.environ.get("HUF_FRAPPE_MCP_URL", "")
AUTH_FILE = os.environ.get("HUF_FRAPPE_MCP_AUTH_FILE", "")

pytestmark = pytest.mark.skipif(
	not (URL and AUTH_FILE), reason="set HUF_FRAPPE_MCP_URL and HUF_FRAPPE_MCP_AUTH_FILE to run"
)

STUDIO = "skill://frappe/studio-app-building/SKILL.md"
FIXTURE_APP = "skillsfixture"


def _auth_header() -> str:
	with open(AUTH_FILE, encoding="utf-8") as handle:
		lines = [line.strip() for line in handle if line.strip() and not line.startswith("#")]
	for line in lines:
		key, _sep, value = line.partition("=")
		if key == "PROBE_AUTH_HEADER" and value:
			return value
	if len(lines) == 1 and not lines[0].startswith("HUF_"):
		return lines[0]
	raise RuntimeError("HUF_FRAPPE_MCP_AUTH_FILE has no Authorization value")


@pytest.fixture(scope="module")
def server_doc():
	value = _auth_header()
	return SimpleNamespace(
		name="frappe-live",
		server_url=URL,
		transport_type="http",
		timeout_seconds=30,
		auth_type="api_key",
		auth_header_name="Authorization",
		get_password=lambda _field: value,
		custom_headers=[],
	)


@pytest.fixture(scope="module")
def entries(server_doc):
	return res.discover_skills(server_doc)


def _fixture_entries(entries):
	return {e.name: e for e in entries if e.skill_path.startswith(f"{FIXTURE_APP}/")}


def _rpc(method, params=None, headers=None, http_method="POST"):
	"""One raw request. Returns (status, response headers, parsed body or None)."""
	all_headers = {
		"Content-Type": "application/json",
		"Accept": "application/json",
		"Authorization": _auth_header(),
		**(headers or {}),
	}
	body = None
	if http_method == "POST":
		body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}).encode()
	request = urllib.request.Request(URL, data=body, headers=all_headers, method=http_method)  # noqa: S310
	try:
		with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
			return response.status, response.headers, json.loads(response.read())
	except urllib.error.HTTPError as exc:
		raw = exc.read()
		return exc.code, exc.headers, (json.loads(raw) if raw else None)


# --------------------------------------------------------------------------- catalog


def test_every_listed_skill_follows_the_sep_shape(entries):
	assert entries, "the server lists no skills; is the frappe app's skills/ folder there?"
	for entry in entries:
		assert entry.supported, (entry.uri, entry.unsupported_reason)
		assert entry.discovery_mode == "sep2640"
		assert entry.name == entry.skill_path.rsplit("/", 1)[-1]  # SEP-2640: name equals the last URI segment
		assert entry.uri in {f.uri for f in entry.files}  # SKILL.md is listed in its own resources
		assert all(f.size is not None and f.digest.startswith("sha256:") for f in entry.files)
	assert len({e.uri for e in entries}) == len(entries)  # no skill twice across pages


def test_the_frappe_studio_skill_reads_with_every_digest_and_size_verified(server_doc, entries):
	studio = next((e for e in entries if e.uri == STUDIO), None)
	assert studio is not None, "skill://frappe/studio-app-building is not listed"

	data = res.read_skill_snapshot(server_doc, STUDIO)

	assert {f.uri for f in studio.files if f.uri != STUDIO} == set(data.texts)
	assert not data.skipped
	for item in studio.files:
		text = data.skill_md if item.uri == STUDIO else data.texts[item.uri]
		assert res.sha256_digest(text) == item.digest, item.rel_path
		assert len(text.encode()) == item.size, item.rel_path
	assert data.skill_md.startswith("---\nname: studio-app-building\n")


def test_get_skill_returns_the_entry_the_listing_has(server_doc, entries):
	listed = next(e for e in entries if e.uri == STUDIO)

	found = res.get_skill(server_doc, STUDIO)

	assert [(f.uri, f.digest, f.size) for f in found.files] == [
		(f.uri, f.digest, f.size) for f in listed.files
	]
	assert found.frontmatter == listed.frontmatter


def test_an_unknown_skill_is_not_found_on_either_sdk(server_doc):
	with pytest.raises(res.SkillNotFound):
		res.get_skill(server_doc, "skill://frappe/no-such-skill/SKILL.md")
	with pytest.raises(res.SkillNotFound):
		res.read_skill_snapshot(server_doc, "skill://frappe/no-such-skill/SKILL.md")


# --------------------------------------------------------------------------- the skillsfixture app


def test_sixty_generated_skills_arrive_across_two_pages_and_the_invalid_one_does_not(entries):
	fixture = _fixture_entries(entries)
	if not fixture:
		pytest.skip(f"the {FIXTURE_APP} app is not installed on this server")

	generated = {n for n in fixture if n.startswith("fx-skill-")}
	assert len(generated) == 60 and len(entries) > 50  # more than one page of 50
	assert "fx-invalid" not in fixture  # Frappe drops it after counting it toward its page
	assert {"fx-notes", "fx-parent", "fx-nested", "fx-binary"} <= set(fixture)


def test_percent_encoded_names_are_decoded_and_the_nested_skill_is_its_own_entry(server_doc, entries):
	fixture = _fixture_entries(entries)
	if not fixture:
		pytest.skip(f"the {FIXTURE_APP} app is not installed on this server")

	notes = fixture["fx-notes"]
	assert {f.rel_path for f in notes.files} >= {"references/my notes.md", "references/café.md"}
	spaced = next(f for f in notes.files if f.rel_path == "references/my notes.md")
	assert spaced.uri.endswith("references/my%20notes.md")
	assert res.read_text_resource(server_doc, spaced.uri, 10_000).startswith("# My notes")
	assert fixture["fx-nested"].skill_path == f"{FIXTURE_APP}/fx-parent/skills/fx-nested"
	assert "skills/fx-nested/SKILL.md" in {f.rel_path for f in fixture["fx-parent"].files}


def test_a_binary_file_is_listed_but_cannot_be_read_as_text(server_doc, entries):
	fixture = _fixture_entries(entries)
	if not fixture:
		pytest.skip(f"the {FIXTURE_APP} app is not installed on this server")

	binary = fixture["fx-binary"]
	assert "assets/logo.png" in {f.rel_path for f in binary.files}
	logo = next(f for f in binary.files if f.rel_path == "assets/logo.png")
	with pytest.raises(res.NotTextResource):
		res.read_text_resource(server_doc, logo.uri, 10_000)


# --------------------------------------------------------------------------- protocol facts


def test_cache_fields_only_come_with_the_latest_revision():
	meta = {
		"io.modelcontextprotocol/protocolVersion": "2026-07-28",
		"io.modelcontextprotocol/clientCapabilities": {},
	}
	_status, _h, latest = _rpc(
		"skills/list",
		{"_meta": meta},
		{"MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "skills/list"},
	)
	_status, _h, legacy = _rpc("skills/list")  # no header: legacy

	assert latest["result"]["ttlMs"] == 300000 and latest["result"]["cacheScope"] == "private"
	assert "ttlMs" not in legacy["result"] and "cacheScope" not in legacy["result"]


def test_an_unsupported_protocol_version_is_http_400_with_code_32022():
	status, _h, body = _rpc("skills/list", headers={"MCP-Protocol-Version": "2024-11-05"})

	assert status == 400 and body["error"]["code"] == -32022
	assert body["error"]["data"]["supported"] == ["2026-07-28", "2025-11-25"]


def test_get_is_method_not_allowed():
	status, headers, _body = _rpc("", http_method="GET")

	assert status == 405 and headers.get("Allow") == "POST"
