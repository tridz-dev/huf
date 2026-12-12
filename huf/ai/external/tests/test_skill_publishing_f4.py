# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
"""F4 review fixes for skills over MCP: malformed URIs, route-level flags, paging, limits, audit.

bench --site <site> run-tests --app huf --module huf.ai.external.tests.test_skill_publishing_f4
"""

import base64
import json
import random
from unittest.mock import patch
from urllib.parse import quote, unquote

import frappe

from huf.ai.external import dispatch
from huf.ai.external.tests import test_skill_publishing as base
from huf.ai.skills.publishing import catalog, limits, validate

NS, PREFIX, UNKNOWN = base.NS, base.PREFIX, base.UNKNOWN
INVALID = "Invalid skill URI"
_ctx, _make = base._ctx, base._make


def _route(message, **conf):
	"""Run ``message`` through the real route handler (flag gates included)."""
	with (
		patch.dict(frappe.conf, conf),
		patch.object(dispatch, "_read_body", return_value=(message, None)),
	):
		return dispatch.handle_mcp_request(_ctx())


def _call(method, **params):
	return {"jsonrpc": "2.0", "id": 7, "method": method, "params": params}


class F4Case(base.SkillPublishingCase):
	# ------------------------------------------------------------ malformed URIs
	def test_invalid_utf8_percent_escapes_are_invalid_params_not_server_errors(self):
		_make("a", files={"references/a.md": "A"})
		reference = self._err(_ctx(), "resources/read", uri=f"{NS}/l4b-a/%2e%2e/SKILL.md")["message"]
		self.assertEqual(reference, INVALID)
		bad = [
			f"{NS}/l4b-a/references/%FF.md",
			f"{NS}/%FF/SKILL.md",
			f"{NS}/l4b-a/%C0%AE",
			f"{NS}/l4b-a/%C0%AE%C0%AE/x",
			f"{NS}/l4b-a/%80",  # a lone continuation byte
			f"{NS}/l4b-a/%E2%82",  # a truncated sequence
			f"{NS}/l4b-a/%ED%A0%80",  # an encoded surrogate
			f"{NS}/l4b-a/%F8%88%80%80%80",
			f"{NS}/l4b-a/a%FFb.md",
			f"{NS}/l4b-a/\ud800.md",  # a raw lone surrogate
			f"{NS}/l4b-a/café.md",  # raw non-ASCII is never canonical
		]
		for uri in bad:
			for method in ("skills/get", "resources/read", "resources/directory/read"):
				error = self._err(_ctx(), method, uri=uri)
				self.assertEqual(error["code"], -32602, (method, uri))
				self.assertIn(error["message"], (INVALID, "Expected a skill's SKILL.md URI"), (method, uri))
		for uri in bad[:6]:  # the same text as every other invalid URI, wherever it appears
			self.assertEqual(self._err(_ctx(), "resources/read", uri=uri)["message"], INVALID, uri)

	def test_uri_fuzz_only_ever_gives_a_parse_or_invalid_params(self):
		_make("a", files={"references/a.md": "A", "café.md": "C"})
		rng = random.Random(4)  # fixed seed: the run is repeatable
		pieces = [
			lambda: "%" + "".join(rng.choice("0123456789abcdefABCDEF") for _ in range(2)),
			lambda: "%" + "".join(rng.choice("0123456789abcdefABCDEF") for _ in range(rng.randint(0, 3))),
			lambda: bytes(rng.randrange(256) for _ in range(rng.randint(1, 4))).decode("latin-1"),
			lambda: chr(rng.randrange(0xD800, 0xE000)),
			lambda: chr(rng.randrange(0x80, 0x3000)),
			lambda: "".join(f"%{rng.randrange(256):02X}" for _ in range(rng.randint(1, 6))),
			lambda: rng.choice(
				["a", "SKILL", ".md", "-", "_", "~", "%2F", "%2e", "%00", "?", "#", "\\", " "]
			),
			lambda: "x" * rng.choice([1, 300, 2500]),
		]
		parsed = invalid = 0
		for _ in range(600):
			tail = "/".join(
				"".join(rng.choice(pieces)() for _ in range(rng.randint(1, 4)))
				for _ in range(rng.randint(1, 4))
			)
			uri = f"{NS}/{rng.choice(['l4b-a', '', '%FF', 'l4b-a'])}/{tail}"
			try:
				catalog.parse_uri(uri)
				parsed += 1
			except catalog.UnknownSkillResource:
				invalid += 1
		self.assertGreater(invalid, 400)
		for uri in (
			f"{NS}/{'%FF' * 2000}",
			f"{NS}/{'a' * 6000}",
			f"{NS}/l4b-a/{'%41' * 3000}",
			"skill://huf-site/" + "\ud800" * 3000,
		):
			with self.assertRaises(catalog.UnknownSkillResource):
				catalog.parse_uri(uri)
		# through the real dispatch, every method: success or -32602, never an exception
		for _ in range(120):
			uri = f"{NS}/l4b-a/" + "".join(rng.choice(pieces)() for _ in range(rng.randint(1, 5)))
			for method in ("skills/get", "resources/read", "resources/directory/read"):
				reply = dispatch.handle_message(_ctx(), _call(method, uri=uri))
				if "error" in reply:
					self.assertEqual(reply["error"]["code"], -32602, (method, uri))
				else:
					self.assertIn("result", reply)

	def test_hostile_cursors_are_invalid_params(self):
		_make("a")
		deep = base64.b64encode(b"[" * 200_000).decode()
		deep_object = base64.b64encode(b'{"v":1,"after":' + b"[" * 200_000).decode()
		not_utf8 = base64.b64encode(b"\xff\xfe\xc0\xae").decode()
		for cursor in (deep, deep_object, not_utf8, "\ud800", "café", {"v": 1}, ["x"], True, "A" * 400_000):
			for method, params in (
				("skills/list", {}),
				("resources/directory/read", {"uri": f"{NS}/l4b-a"}),
			):
				self.assertEqual(self._err(_ctx(), method, cursor=cursor, **params)["code"], -32602, method)

	# ------------------------------------------------------------ route-level flags
	def test_route_flag_matrix(self):
		_make("a")
		tools, skills = "huf_mcp_published_capabilities", "huf_mcp_publish_skills"
		init = _call("initialize", protocolVersion="2025-11-25")

		def code(reply):
			return reply["error"]["code"] if "error" in reply else None

		off = {tools: 0, skills: 0}
		for message in (
			init,
			_call("tools/list"),
			_call("skills/list"),
			_call("resources/list"),
			_call("ping"),
		):
			self.assertEqual(code(_route(message, **off)), -32601, message["method"])

		only_tools = {tools: 1, skills: 0}
		caps = _route(init, **only_tools)["result"]["capabilities"]
		self.assertEqual(caps, {"tools": {"listChanged": False}})
		self.assertIsNone(code(_route(_call("tools/list"), **only_tools)))
		self.assertIsNone(code(_route(_call("ping"), **only_tools)))
		for method in (
			"skills/list",
			"skills/get",
			"resources/read",
			"resources/directory/read",
			"resources/list",
		):
			self.assertEqual(
				code(_route(_call(method, uri=f"{NS}/l4b-a/SKILL.md"), **only_tools)), -32601, method
			)

		only_skills = {tools: 0, skills: 1}
		caps = _route(init, **only_skills)["result"]["capabilities"]
		self.assertNotIn("tools", caps)
		self.assertEqual(caps["resources"], {})
		self.assertIn("io.modelcontextprotocol/skills", caps["extensions"])
		for method in ("tools/list", "tools/call"):
			self.assertEqual(
				code(_route(_call(method, name="x", arguments={}), **only_skills)), -32601, method
			)
		listed = _route(_call("skills/list"), **only_skills)
		self.assertEqual([e["frontmatter"]["name"] for e in listed["result"]["skills"]], ["l4b-a"])
		self.assertIsNone(code(_route(_call("ping"), **only_skills)))

		both = {tools: 1, skills: 1}
		caps = _route(init, **both)["result"]["capabilities"]
		self.assertEqual(set(caps), {"tools", "resources", "extensions"})
		self.assertIsNone(code(_route(_call("tools/list"), **both)))
		self.assertEqual(len(_route(_call("skills/list"), **both)["result"]["skills"]), 1)

	# ------------------------------------------------------------ directory paging
	def test_directory_read_pages_and_cursors_are_scoped_to_the_directory(self):
		files = {f"references/f{i:03d}.md": str(i) for i in range(60)} | {"scripts/a.py": "a"}
		_make("a", files=files)
		root, refs = f"{NS}/l4b-a", f"{NS}/l4b-a/references"

		def pages(uri):
			seen, cursor, count = [], None, 0
			while True:
				result = self._ok(
					_ctx(), "resources/directory/read", uri=uri, **({"cursor": cursor} if cursor else {})
				)
				self.assertLessEqual(len(result["resources"]), 50)
				seen += [r["uri"] for r in result["resources"]]
				count += 1
				cursor = result.get("nextCursor")
				if not cursor:
					return seen, count

		seen, count = pages(refs)
		self.assertEqual(count, 2)
		self.assertEqual(seen, sorted(set(seen)))
		self.assertEqual(len(seen), 60)
		self.assertEqual(seen[0], f"{refs}/f000.md")
		self.assertEqual(pages(root)[0], [f"{root}/SKILL.md", refs, f"{root}/scripts"])

		first = self._ok(_ctx(), "resources/directory/read", uri=refs)
		cursor = first["nextCursor"]
		for method, params in (
			("resources/directory/read", {"uri": root}),  # another directory's cursor
			("resources/directory/read", {"uri": f"{refs}/"}),
			("skills/list", {}),  # a directory cursor on the skills list
		):
			self.assertEqual(self._err(_ctx(), method, cursor=cursor, **params)["code"], -32602, params)
		list_cursor = base64.b64encode(json.dumps({"v": 1, "after": f"{NS}/a"}).encode()).decode()
		self.assertEqual(
			self._err(_ctx(), "resources/directory/read", uri=refs, cursor=list_cursor)["code"], -32602
		)

	# ------------------------------------------------------------ limits
	def _publish_unchecked(self, doc):
		frappe.db.set_value("Skill", doc.name, "publish_over_mcp", 1)
		frappe.cache.delete_keys("huf:skills-pub:")

	def test_file_count_includes_skill_md_at_511_512_and_513_rows(self):
		for rows, served in ((511, True), (512, False), (513, False)):
			with self.subTest(rows=rows):
				self._cleanup()
				doc = frappe.get_doc(
					{
						"doctype": "Skill",
						"skill_name": f"{PREFIX}_cnt",
						"title": "cnt",
						"description": "d",
						"instructions": "i",
						"status": "Active",
						"published_clients": [{"client_type": "Huf API Key", "client_ref": base.KEY}],
						"skill_files": [{"file_path": f"f/{i:04d}.txt", "content": "x"} for i in range(rows)],
					}
				)
				blockers = validate.publish_blockers(doc, check_unique=False)
				self.assertEqual(not blockers, served, blockers)
				if not served:
					self.assertIn("SKILL.md", " ".join(blockers))
					self.assertIn("511", " ".join(blockers))
				if rows <= 512:  # the form's own row cap; 513 cannot even be saved
					doc.insert(ignore_permissions=True)
					self._publish_unchecked(doc)
					self.assertEqual(self._names() == {"l4b-cnt"}, served)
					if served:
						entry = self._ok(_ctx(), "skills/get", uri=f"{NS}/l4b-cnt/SKILL.md")["skill"]
						self.assertEqual(len(entry["resources"]), 512)
					else:
						self._assert_unknown(_ctx(), "l4b-cnt")

	def test_a_512_row_skill_is_refused_at_publish_time_with_a_reason(self):
		doc = _make(
			"cnt",
			publish_over_mcp=0,
			files={f"f/{i:04d}.txt": "x" for i in range(512)},
		)
		doc.publish_over_mcp = 1
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)
		self.assertIn("511", json.dumps(frappe.local.message_log))
		frappe.clear_messages()

	def test_the_validator_and_the_server_share_one_limit(self):
		self.assertIs(catalog.limits, limits)
		self.assertIsNone(limits.served_limit_problem(512, 10))
		self.assertTrue(limits.served_limit_problem(513, 10))
		self.assertIsNone(limits.served_limit_problem(1, limits.MAX_SERVED_BYTES))
		self.assertTrue(limits.served_limit_problem(1, limits.MAX_SERVED_BYTES + 1))

	def test_over_16_mib_is_skipped_and_logged_and_cannot_be_published(self):
		chunk = "a" * (256 * 1024)
		files = {f"big/{i:03d}.txt": chunk for i in range(65)}  # 16.25 MiB
		with patch.dict(frappe.conf, {"huf_mcp_skill_max_bytes": 64 * 1024 * 1024}):
			doc = _make("big", publish_over_mcp=0, files=files)
			doc.publish_over_mcp = 1
			with self.assertRaises(frappe.ValidationError):
				doc.save(ignore_permissions=True)
			frappe.clear_messages()
		self._publish_unchecked(doc)
		with patch.object(catalog.audit, "emit") as emit:
			self.assertEqual(self._names(), set())
			self._assert_unknown(_ctx(), "l4b-big")
		reasons = [c.kwargs.get("reason", "") for c in emit.call_args_list if c.args[0] == "skill_skipped"]
		self.assertTrue(any("bytes" in reason for reason in reasons), reasons)

	def test_just_under_16_mib_is_served(self):
		chunk = "a" * (256 * 1024)
		files = {f"big/{i:03d}.txt": chunk for i in range(63)}  # 15.75 MiB
		with patch.dict(frappe.conf, {"huf_mcp_skill_max_bytes": 64 * 1024 * 1024}):
			_make("under", files=files)
		self.assertEqual(self._names(), {"l4b-under"})

	# ------------------------------------------------------------ non-ASCII names
	def test_non_ascii_and_special_file_names_round_trip(self):
		names = {
			"references/café.md": "café ✓",
			"日本語/メモ.md": "メモ",
			"50%.md": "half",
			"a b+c (1).md": "spaced",
			"q&a=1.md": "amp",
		}
		_make("uni", files=names)
		(entry,) = self._list_all(_ctx())
		by_uri = {r["uri"]: r for r in entry["resources"]}
		self.assertEqual(len(by_uri), len(names) + 1)
		for path, text in names.items():
			uri = catalog.resource_uri("l4b-uni", path)
			self.assertEqual(uri, f"{NS}/l4b-uni/" + quote(path, safe="/"))
			self.assertTrue(uri.isascii(), uri)
			self.assertEqual(unquote(uri.split("/l4b-uni/", 1)[1]), path)
			data = text.encode("utf-8")
			self.assertEqual(by_uri[uri]["size"], len(data))
			self.assertEqual(by_uri[uri]["digest"], catalog.sha256_digest(data))
			read = self._ok(_ctx(), "resources/read", uri=uri)["contents"][0]
			self.assertEqual((read["uri"], read["text"]), (uri, text))
		self.assertIn(f"{NS}/l4b-uni/50%25.md", by_uri)
		self.assertIn(f"{NS}/l4b-uni/caf%C3%A9.md".replace("caf", "references/caf"), by_uri)
		listing = self._ok(_ctx(), "resources/directory/read", uri=f"{NS}/l4b-uni/references")
		self.assertEqual([r["uri"] for r in listing["resources"]], [f"{NS}/l4b-uni/references/caf%C3%A9.md"])

	# ------------------------------------------------------------ audit
	def test_skipped_skill_is_logged_once_per_version_not_per_request(self):
		doc = _make("bad", publish_over_mcp=0)
		frappe.db.set_value("Skill", doc.name, {"publish_over_mcp": 1, "description": ""})
		_make("good")
		with patch.object(catalog.audit, "emit") as emit:
			for _ in range(5):
				self._names()
				self._assert_unknown(_ctx(), "l4b-nothere")
				self._err(_ctx(), "skills/get", uri=f"{NS}/l4b-bad/SKILL.md")
		skipped = [c for c in emit.call_args_list if c.args[0] == "skill_skipped"]
		self.assertEqual(len(skipped), 1, skipped)
		frappe.db.set_value("Skill", doc.name, "instructions", "changed")  # a new version is reported again
		with patch.object(catalog.audit, "emit") as emit:
			self._names()
			self._names()
		self.assertEqual(len([c for c in emit.call_args_list if c.args[0] == "skill_skipped"]), 1)

	def test_a_duplicate_name_is_logged_once(self):
		_make("dup")
		other = _make("dup2", publish_over_mcp=0)
		frappe.db.sql(
			"update `tabSkill` set skill_name=%s, publish_over_mcp=1 where name=%s",
			(f"{PREFIX}-dup", other.name),
		)
		with patch.object(catalog.audit, "emit") as emit:
			for _ in range(4):
				self._names()
		skipped = [c for c in emit.call_args_list if c.args[0] == "skill_skipped"]
		self.assertEqual(len(skipped), 1, skipped)

	def test_directory_read_is_audited_with_count_and_uri_only(self):
		_make("a", instructions="TOP-SECRET-BODY", files={"references/a.md": "FILE-SECRET"})
		with patch("huf.ai.external.skill_methods.audit.emit") as emit:
			self._ok(_ctx(), "resources/directory/read", uri=f"{NS}/l4b-a")
			self._ok(_ctx(), "resources/directory/read", uri=NS)
		events = [(c.args[0], c.kwargs) for c in emit.call_args_list]
		self.assertEqual(len(events), 2)
		self.assertEqual(events[0], ("skill_read", {"uri": f"{NS}/l4b-a", "count": 2}))
		self.assertEqual(events[1], ("skill_read", {"uri": NS, "count": 1}))
		self.assertNotIn("SECRET", repr(emit.call_args_list))


# The inherited L4b tests run in their own module; here only the F4 cases run.
for _name in dir(base.SkillPublishingCase):
	if _name.startswith("test_") and _name not in vars(F4Case):
		setattr(F4Case, _name, None)
