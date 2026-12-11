# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
"""Bench tests for SEP-2640 skills on the Huf MCP endpoint (L4b).

bench --site <site> run-tests --app huf --module huf.ai.external.tests.test_skill_publishing
"""

import base64
import hashlib
import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.external import dispatch, skill_methods
from huf.ai.skills.mcp_skills.diff import sha256_text
from huf.ai.skills.publishing import catalog, limits
from huf.ai.skills.publishing.frontmatter import split_skill_md
from huf.ai.skills.publishing.render import parse_skill_md
from huf.api.v1.context import AuthMode, RequestContext

PREFIX = "l4b"
KEY = "l4b-key"
OTHER_KEY = "l4b-other-key"
ADMIN = "Administrator"
READER = "l4b-reader@example.com"
OUTSIDER = "l4b-outsider@example.com"
BOTH = ["mcp:read", "skills:read"]
UNKNOWN = "Unknown skill resource"
NS = "skill://huf-site"


def _user(email, roles):
	if not frappe.db.exists("User", email):
		doc = frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": "l4b", "send_welcome_email": 0}
		)
		for role in roles:
			doc.append("roles", {"role": role})
		doc.insert(ignore_permissions=True)
	return email


def _ctx(user=ADMIN, key=KEY, scopes=BOTH, mode=AuthMode.API_KEY):
	return RequestContext(user=user, auth_mode=mode, credential_id=key, credential_scopes=scopes)


def _rpc(ctx, method, **params):
	return dispatch.handle_message(ctx, {"jsonrpc": "2.0", "id": 1, "method": method, "params": params})


def _make(name, files=None, clients=(KEY,), **fields):
	values = {
		"doctype": "Skill",
		"skill_name": f"{PREFIX}_{name}",
		"title": name,
		"description": f"Skill {name}",
		"instructions": f"Instructions for {name}.",
		"status": "Active",
		"source_type": "Local",
		"publish_over_mcp": 1,
		"published_clients": [{"client_type": "Huf API Key", "client_ref": key} for key in clients],
		"skill_files": [{"file_path": path, "content": text} for path, text in (files or {}).items()],
		**fields,
	}
	return frappe.get_doc(values).insert(ignore_permissions=True)


class SkillPublishingCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user(ADMIN)
		_user(READER, ["System Manager"])
		_user(OUTSIDER, [])

	def setUp(self):
		frappe.set_user(ADMIN)
		self.flag = patch.dict(frappe.conf, {"huf_mcp_publish_skills": 1})
		self.flag.start()
		self._cleanup()

	def tearDown(self):
		self.flag.stop()
		self._cleanup()

	def _cleanup(self):
		frappe.set_user(ADMIN)
		names = frappe.get_all("Skill", filters={"skill_name": ["like", f"{PREFIX}%"]}, pluck="name")
		if names:
			frappe.db.delete("Skill File", {"parent": ["in", names]})
			frappe.db.delete("MCP Capability Client", {"parent": ["in", names], "parenttype": "Skill"})
			frappe.db.delete("Skill", {"name": ["in", names]})
		frappe.cache.delete_keys("huf:skills-pub:")
		frappe.cache.delete_keys("huf:skills-skip:")
		frappe.db.commit()

	# ------------------------------------------------------------ helpers
	def _ok(self, ctx, method, **params):
		reply = _rpc(ctx, method, **params)
		self.assertNotIn("error", reply, reply)
		return reply["result"]

	def _err(self, ctx, method, **params):
		reply = _rpc(ctx, method, **params)
		self.assertIn("error", reply, reply)
		return reply["error"]

	def _list_all(self, ctx):
		entries, cursor = [], None
		for _page in range(20):
			result = self._ok(ctx, "skills/list", **({"cursor": cursor} if cursor else {}))
			entries += result["skills"]
			cursor = result.get("nextCursor")
			if not cursor:
				return entries
		self.fail("too many pages")

	def _names(self, ctx=None):
		return {e["frontmatter"]["name"] for e in self._list_all(ctx or _ctx())}

	def _assert_unknown(self, ctx, name, rel="SKILL.md"):
		uri = f"{NS}/{name}/{rel}"
		for method in ("skills/get", "resources/read"):
			error = self._err(ctx, method, uri=uri)
			self.assertEqual((error["code"], error["message"]), (-32602, UNKNOWN), (method, uri))

	# ------------------------------------------------------------ flags, scopes, version
	def test_flag_off_methods_are_not_found_and_extension_is_not_declared(self):
		_make("a")
		with patch.dict(frappe.conf, {"huf_mcp_publish_skills": 0}):
			for method in skill_methods.METHODS:
				self.assertEqual(self._err(_ctx(), method, uri=f"{NS}/l4b-a/SKILL.md")["code"], -32601)
			caps = self._ok(_ctx(), "initialize", protocolVersion="2025-11-25")["capabilities"]
		self.assertEqual(caps, {"tools": {"listChanged": False}})

	def test_flag_on_declares_extension_and_resources(self):
		with patch.dict(frappe.conf, {"huf_mcp_published_capabilities": 1}):
			caps = self._ok(_ctx(), "initialize", protocolVersion="2025-11-25")["capabilities"]
		self.assertEqual(caps["resources"], {})
		self.assertEqual(caps["extensions"], {"io.modelcontextprotocol/skills": {"directoryRead": True}})
		self.assertIn("tools", caps)

	def test_skills_only_site_declares_no_tools_and_refuses_tool_methods(self):
		caps = self._ok(_ctx(), "initialize")["capabilities"]
		self.assertNotIn("tools", caps)
		self.assertIn("extensions", caps)
		for method in ("tools/list", "tools/call"):
			message = {"jsonrpc": "2.0", "id": 4, "method": method, "params": {}}
			with patch.object(dispatch, "_read_body", return_value=(message, None)):
				self.assertEqual(dispatch.handle_mcp_request(_ctx())["error"]["code"], -32601)

	def test_protocol_version_echo(self):
		for requested, expected in (
			("2025-11-25", "2025-11-25"),
			("2025-06-18", "2025-06-18"),
			("2026-07-28", "2025-11-25"),
			("1999-01-01", "2025-11-25"),
			(None, "2025-11-25"),
			(["2025-06-18"], "2025-11-25"),
		):
			params = {} if requested is None else {"protocolVersion": requested}
			self.assertEqual(self._ok(_ctx(), "initialize", **params)["protocolVersion"], expected)

	def test_missing_skills_read_scope_is_refused(self):
		_make("a")
		for scopes in (["mcp:read"], ["skills:read"], [], ["mcp:read", "agents:run"]):
			error = self._err(_ctx(scopes=scopes), "skills/list")
			self.assertEqual(error["code"], -32001, scopes)
		self.assertEqual(len(self._list_all(_ctx(scopes=BOTH))), 1)

	def test_scopes_none_counts_as_both_but_client_allowlist_still_applies(self):
		_make("a")
		self.assertEqual(self._names(_ctx(scopes=None)), {"l4b-a"})
		self.assertEqual(self._names(_ctx(scopes=None, key=OTHER_KEY)), set())

	# ------------------------------------------------------------ visibility
	def test_invisible_skills_are_unlisted_and_look_unknown(self):
		_make("draft", status="Draft")
		_make("disabled", status="Disabled")
		_make("off", publish_over_mcp=0)
		_make("noclient", clients=())
		_make("otherclient", clients=(OTHER_KEY,))
		_make("incomplete")
		frappe.db.set_value("Skill", f"{PREFIX}_incomplete", "files_incomplete", 1)
		_make("fromserver")  # becomes MCP-origin behind the save-time check
		frappe.db.set_value("Skill", f"{PREFIX}_fromserver", "source_type", "MCP")
		_make("visible")
		self.assertEqual(self._names(), {"l4b-visible"})
		for name in (
			"draft",
			"disabled",
			"off",
			"noclient",
			"otherclient",
			"incomplete",
			"fromserver",
			"nothere",
		):
			self._assert_unknown(_ctx(), f"l4b-{name}")

	def test_converted_skill_needs_confirmation_and_changed_instructions(self):
		_make("conv", instructions="Imported text.")
		name = f"{PREFIX}_conv"
		digest = sha256_text("Imported text.")
		frappe.db.set_value("Skill", name, {"converted_from_mcp": 1, "converted_instructions_digest": digest})
		self.assertEqual(self._names(), set())  # not confirmed
		frappe.db.set_value("Skill", name, "confirm_publish_converted", 1)
		self.assertEqual(self._names(), set())  # still the imported text
		frappe.db.set_value("Skill", name, "instructions", "Rewritten by an admin.")
		self.assertEqual(self._names(), {"l4b-conv"})
		frappe.db.set_value("Skill", name, "instructions", "Imported text.")
		self.assertEqual(self._names(), set())

	def test_user_without_skill_read_sees_nothing(self):
		_make("a")
		self.assertEqual(self._names(_ctx(user=READER)), {"l4b-a"})
		self.assertEqual(self._list_all(_ctx(user=OUTSIDER)), [])
		self._assert_unknown(_ctx(user=OUTSIDER), "l4b-a")

	def test_browser_session_is_not_an_mcp_client(self):
		_make("a")
		self.assertEqual(self._list_all(_ctx(mode=AuthMode.SESSION, key=None)), [])

	def test_unpublish_takes_effect_on_the_next_request_with_a_warm_cache(self):
		_make("a")
		uri = f"{NS}/l4b-a/SKILL.md"
		self._ok(_ctx(), "skills/get", uri=uri)
		self._ok(_ctx(), "resources/read", uri=uri)
		name = f"{PREFIX}_a"
		for field, off in (
			("publish_over_mcp", 0),
			("status", "Disabled"),
			("source_type", "MCP"),
		):
			original = frappe.db.get_value("Skill", name, field)
			# update_modified=False keeps the cache key, so a cached answer would still be served.
			frappe.db.set_value("Skill", name, field, off, update_modified=False)
			self._assert_unknown(_ctx(), "l4b-a")
			self.assertEqual(self._list_all(_ctx()), [])
			frappe.db.set_value("Skill", name, field, original, update_modified=False)
			self._ok(_ctx(), "skills/get", uri=uri)
		frappe.db.delete("MCP Capability Client", {"parent": name})
		self._assert_unknown(_ctx(), "l4b-a")

	def test_duplicate_published_name_serves_neither_and_logs(self):
		_make("dup")
		other = _make("dup2", publish_over_mcp=0)
		# "l4b-dup" and "l4b_dup" publish under the same name; the save-time check cannot see it here.
		frappe.db.sql(
			"update `tabSkill` set skill_name=%s, publish_over_mcp=1 where name=%s",
			(f"{PREFIX}-dup", other.name),
		)
		with patch.object(catalog.audit, "emit") as emit:
			self.assertEqual(self._names(), set())
		reasons = [c.kwargs.get("reason", "") for c in emit.call_args_list if c.args[0] == "skill_skipped"]
		self.assertTrue(any("share this name" in reason for reason in reasons), reasons)
		self._assert_unknown(_ctx(), "l4b-dup")

	# ------------------------------------------------------------ list, get, read
	def test_pagination_over_120_skills_never_splits_an_entry(self):
		for i in range(120):
			_make(f"p{i:03d}", files={"references/a.md": "A", "scripts/b.py": "print(1)"})
		seen, cursor, pages = [], None, 0
		while True:
			result = self._ok(_ctx(), "skills/list", **({"cursor": cursor} if cursor else {}))
			pages += 1
			self.assertLessEqual(len(result["skills"]), skill_methods.PAGE_SIZE)
			for entry in result["skills"]:
				self.assertEqual(len(entry["resources"]), 3)  # SKILL.md and both files, whole
			seen += [e["uri"] for e in result["skills"]]
			cursor = result.get("nextCursor")
			if not cursor:
				break
		self.assertGreaterEqual(pages, 3)
		self.assertEqual(len(seen), 120)
		self.assertEqual(len(set(seen)), 120)
		self.assertEqual(seen, sorted(seen))

	def test_bad_cursors_are_invalid_params(self):
		_make("a")
		wrong_shape = base64.b64encode(json.dumps({"v": 2, "after": "x"}).encode()).decode()
		not_json = base64.b64encode(b"hello").decode()
		for cursor in ("!!!", wrong_shape, not_json, "", 5):
			self.assertEqual(self._err(_ctx(), "skills/list", cursor=cursor)["code"], -32602, cursor)

	def test_digest_and_size_match_the_bytes_read(self):
		files = {
			"references/a.md": "# A\n— café ✓\n",
			"my notes.md": "spaced",
			"scripts/run.py": "print('x')\n",
		}
		_make("dg", files=files, license="MIT", skill_metadata=json.dumps({"team": "ops"}))
		(entry,) = self._list_all(_ctx())
		uris = {r["uri"] for r in entry["resources"]}
		self.assertIn(f"{NS}/l4b-dg/my%20notes.md", uris)
		self.assertIn(entry["uri"], uris)
		self.assertEqual(len(uris), 4)
		for resource in entry["resources"]:
			text = self._ok(_ctx(), "resources/read", uri=resource["uri"])["contents"][0]
			data = text["text"].encode("utf-8")
			self.assertEqual(resource["digest"], "sha256:" + hashlib.sha256(data).hexdigest())
			self.assertEqual(resource["size"], len(data))
			self.assertRegex(resource["digest"], r"^sha256:[0-9a-f]{64}$")
		read = self._ok(_ctx(), "resources/read", uri=f"{NS}/l4b-dg/references/a.md")["contents"][0]
		self.assertEqual((read["mimeType"], read["text"]), ("text/markdown", files["references/a.md"]))
		py = self._ok(_ctx(), "resources/read", uri=f"{NS}/l4b-dg/scripts/run.py")["contents"][0]
		self.assertNotEqual(py["mimeType"], "text/markdown")

	def test_skill_md_frontmatter_equals_the_entry_frontmatter(self):
		_make(
			"fm",
			license="Apache-2.0",
			compatibility="Needs bench",
			allowed_tools="Read",
			skill_metadata=json.dumps({"team": "ops"}),
			author="Someone",
			version="1.2",
			source_url="https://example.com/never-leaks",
			provider_app="never_leaks",
		)
		(entry,) = self._list_all(_ctx())
		text = self._ok(_ctx(), "resources/read", uri=entry["uri"])["contents"][0]["text"]
		frontmatter, body = split_skill_md(text)
		self.assertEqual(frontmatter, entry["frontmatter"])
		self.assertEqual(frontmatter["name"], "l4b-fm")
		self.assertEqual(body, "Instructions for fm.")
		self.assertEqual(frontmatter["metadata"]["team"], "ops")
		self.assertEqual(parse_skill_md(text)["license"], "Apache-2.0")
		self.assertNotIn("never", text)
		self.assertNotIn("never", json.dumps(entry))
		got = self._ok(_ctx(), "skills/get", uri=entry["uri"])["skill"]
		self.assertEqual(got, entry)

	def test_skills_get_needs_a_skill_md_uri(self):
		_make("a", files={"references/a.md": "A"})
		self.assertEqual(self._err(_ctx(), "skills/get", uri=f"{NS}/l4b-a/references/a.md")["code"], -32602)
		self.assertEqual(self._err(_ctx(), "skills/get", uri=f"{NS}/l4b-a")["code"], -32602)
		self.assertEqual(self._err(_ctx(), "skills/get")["code"], -32602)

	def test_no_cache_hints_and_resources_list_is_empty(self):
		_make("a")
		self.assertEqual(self._ok(_ctx(), "resources/list"), {"resources": []})
		for method, params in (
			("skills/list", {}),
			("skills/get", {"uri": f"{NS}/l4b-a/SKILL.md"}),
			("resources/read", {"uri": f"{NS}/l4b-a/SKILL.md"}),
			("resources/directory/read", {"uri": f"{NS}/l4b-a"}),
		):
			result = self._ok(_ctx(), method, **params)
			self.assertNotIn("ttlMs", result)
			self.assertNotIn("cacheScope", result)

	# ------------------------------------------------------------ URIs
	def test_non_canonical_uris_are_invalid_params(self):
		_make("a", files={"references/a.md": "A"})
		bad = [
			f"{NS}/l4b-a/../l4b-a/SKILL.md",
			f"{NS}/l4b-a/./SKILL.md",
			f"{NS}/l4b-a/%2e%2e/SKILL.md",
			f"{NS}/l4b-a/.hidden/x.md",
			f"{NS}/l4b-a/references/a.md?x=1",
			f"{NS}/l4b-a/SKILL.md#frag",
			f"{NS}/l4b-a/references//a.md",
			f"{NS}/l4b-a/SKILL.md/",
			f"{NS}/l4b-a/references%2Fa.md",
			f"{NS}/l4b-a/references/a%2Emd",
			f"{NS}/l4b-a/references/a.md%00",
			f"{NS}/l4b-a/references/a\x00.md",
			f"{NS}/l4b-a\\SKILL.md",
			f"{NS}/L4B-A/SKILL.md",
			"skill://other-site/l4b-a/SKILL.md",
			"skill://huf-site.evil/l4b-a/SKILL.md",
			"SKILL://huf-site/l4b-a/SKILL.md",
			"file:///etc/passwd",
			"skill:///l4b-a/SKILL.md",
			"",
			None,
			5,
		]
		for uri in bad:
			for method in ("skills/get", "resources/read", "resources/directory/read"):
				error = self._err(_ctx(), method, uri=uri)
				self.assertEqual(error["code"], -32602, (method, uri))
		# the same skill is fine through its canonical URI
		self._ok(_ctx(), "resources/read", uri=f"{NS}/l4b-a/references/a.md")

	def test_percent_encoding_must_be_the_canonical_form(self):
		_make("a", files={"my notes.md": "N"})
		self._ok(_ctx(), "resources/read", uri=f"{NS}/l4b-a/my%20notes.md")
		for uri in (f"{NS}/l4b-a/my notes.md", f"{NS}/l4b-a/my%20notes%2Emd", f"{NS}/l4b-a/my%20notes.MD"):
			self.assertEqual(self._err(_ctx(), "resources/read", uri=uri)["code"], -32602, uri)

	# ------------------------------------------------------------ directory read
	def test_directory_read(self):
		_make("a", files={"references/a.md": "A", "references/deep/b.md": "B", "scripts/c.py": "c"})
		_make("hidden", clients=(OTHER_KEY,))

		def children(uri):
			result = self._ok(_ctx(), "resources/directory/read", uri=uri)
			return {r["uri"]: r for r in result["resources"]}

		root = children(f"{NS}/l4b-a")
		self.assertEqual(set(root), {f"{NS}/l4b-a/SKILL.md", f"{NS}/l4b-a/references", f"{NS}/l4b-a/scripts"})
		self.assertEqual(root[f"{NS}/l4b-a/references"]["mimeType"], "inode/directory")
		self.assertEqual(root[f"{NS}/l4b-a/SKILL.md"]["name"], "l4b-a")
		self.assertEqual(root[f"{NS}/l4b-a/SKILL.md"]["description"], "Skill a")
		sub = children(f"{NS}/l4b-a/references")
		self.assertEqual(set(sub), {f"{NS}/l4b-a/references/a.md", f"{NS}/l4b-a/references/deep"})
		self.assertEqual(set(children(NS)), {f"{NS}/l4b-a"})
		self.assertEqual(set(children(f"{NS}/l4b-a/references/deep")), {f"{NS}/l4b-a/references/deep/b.md"})
		for uri in (
			f"{NS}/l4b-a/references/a.md",  # a file
			f"{NS}/l4b-a/nothere",
			f"{NS}/l4b-hidden",
			f"{NS}/l4b-nothere",
		):
			error = self._err(_ctx(), "resources/directory/read", uri=uri)
			self.assertEqual(error["code"], -32602, uri)

	# ------------------------------------------------------------ cache and audit
	def test_cache_holds_only_digests_and_a_changed_skill_gets_new_digests(self):
		doc = _make("a", files={"references/a.md": "one"})
		(first,) = self._list_all(_ctx())
		key = f"huf:skills-pub:v1:{doc.name}:{frappe.db.get_value('Skill', doc.name, 'modified')}"
		cached = frappe.cache.get_value(key, expires=True)
		self.assertEqual(set(cached), {"SKILL.md", "references/a.md"})
		for digest, size in cached.values():
			self.assertRegex(digest, r"^sha256:[0-9a-f]{64}$")
			self.assertIsInstance(size, int)
		doc.reload()
		doc.skill_files[0].content = "two!"
		doc.save(ignore_permissions=True)
		(second,) = self._list_all(_ctx())
		self.assertNotEqual(first["resources"], second["resources"])
		read = self._ok(_ctx(), "resources/read", uri=f"{NS}/l4b-a/references/a.md")["contents"][0]["text"]
		self.assertEqual(read, "two!")

	def test_audit_events_carry_counts_and_uris_but_never_content(self):
		_make("a", instructions="TOP-SECRET-BODY", files={"references/a.md": "FILE-SECRET"})
		with patch("huf.ai.external.skill_methods.audit.emit") as emit:
			self._list_all(_ctx())
			self._ok(_ctx(), "resources/read", uri=f"{NS}/l4b-a/references/a.md")
		events = {c.args[0] for c in emit.call_args_list}
		self.assertEqual(events, {"skills_list", "skill_read"})
		self.assertNotIn("SECRET", repr(emit.call_args_list))
		listed = next(c for c in emit.call_args_list if c.args[0] == "skills_list")
		self.assertEqual(listed.kwargs["count"], 1)

	def test_file_over_limits_or_with_a_bad_path_is_not_served(self):
		doc = _make("a", files={"references/a.md": "A"})
		self.assertEqual(self._names(), {"l4b-a"})
		frappe.db.set_value("Skill File", {"parent": doc.name}, "file_path", "../escape.md")
		frappe.cache.delete_keys("huf:skills-pub:")
		self.assertEqual(self._names(), set())
		self._assert_unknown(_ctx(), "l4b-a")
		with patch.object(limits, "MAX_SERVED_FILES", 1):
			frappe.db.set_value("Skill File", {"parent": doc.name}, "file_path", "references/a.md")
			frappe.cache.delete_keys("huf:skills-pub:")
			self.assertEqual(self._names(), set())
