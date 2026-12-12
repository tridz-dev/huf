# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
"""F5 review fixes for skills over MCP: refused requests are audited, a file read is one row.

bench --site <site> run-tests --app huf --module huf.ai.external.tests.test_skill_publishing_f5
"""

from unittest.mock import patch

import frappe

from huf.ai.external import dispatch, skill_methods
from huf.ai.external.tests import test_skill_publishing as base
from huf.ai.external.tests.test_skill_publishing_f4 import _call
from huf.ai.skills.publishing import catalog
from huf.api.v1.context import AuthMode

NS, UNKNOWN = base.NS, base.UNKNOWN
_ctx, _make = base._ctx, base._make


class F5Case(base.SkillPublishingCase):
	def _denials(self, emit):
		return [c.kwargs for c in emit.call_args_list if c.args[0] == "deny"]

	def _refused(self, method, ctx=None, **params):
		with patch("huf.ai.external.skill_methods.audit.emit") as emit:
			error = self._err(ctx or _ctx(), method, **params)
		return error, self._denials(emit)

	# ------------------------------------------------------------ audit of refusals
	def test_an_unknown_skill_is_audited_with_a_reason_and_the_same_answer(self):
		error, denied = self._refused("resources/read", uri=f"{NS}/l4b-nothere/SKILL.md")
		self.assertEqual((error["code"], error["message"]), (-32602, UNKNOWN))
		self.assertEqual(
			denied,
			[
				{
					"method": "resources/read",
					"code": -32602,
					"reason": "unknown_or_invisible",
					"uri": f"{NS}/l4b-nothere/SKILL.md",
				}
			],
		)

	def test_an_invisible_skill_looks_like_an_unknown_one_but_is_audited(self):
		_make("a", clients=("someone-else",))
		error, denied = self._refused("skills/get", uri=f"{NS}/l4b-a/SKILL.md")
		self.assertEqual(error["message"], UNKNOWN)
		self.assertEqual([d["reason"] for d in denied], ["unknown_or_invisible"])

	def test_a_caller_without_a_client_is_told_apart_in_the_log_only(self):
		_make("a")
		error, denied = self._refused("skills/get", _ctx(key=None), uri=f"{NS}/l4b-a/SKILL.md")
		self.assertEqual(error["message"], UNKNOWN)
		self.assertEqual([d["reason"] for d in denied], ["no_client"])

	def test_a_bad_uri_is_audited(self):
		_make("a")
		for uri, reason in (
			(f"{NS}/l4b-a/%FF", "invalid_uri"),
			(f"{NS}/../x", "invalid_uri"),
			("skill://other/x/SKILL.md", "invalid_uri"),
			(f"{NS}/l4b-a/references/missing.md", "unknown_or_invisible"),
		):
			_error, denied = self._refused("resources/read", uri=uri)
			self.assertEqual([d["reason"] for d in denied], [reason], uri)
			self.assertEqual(denied[0]["code"], -32602)

	def test_other_refusals_have_their_own_reason(self):
		_make("a")
		_e, denied = self._refused("resources/directory/read", uri=f"{NS}/l4b-a/nope")
		self.assertEqual([d["reason"] for d in denied], ["unknown_directory"])
		_e, denied = self._refused("skills/get", uri=f"{NS}/l4b-a/references")
		self.assertEqual([d["reason"] for d in denied], ["not_skill_md"])
		_e, denied = self._refused("skills/list", cursor="not-a-cursor")
		self.assertEqual([d["reason"] for d in denied], ["bad_cursor"])

	def test_a_missing_scope_is_audited(self):
		_make("a")
		error, denied = self._refused("skills/list", _ctx(scopes=["mcp:read"]))
		self.assertEqual(error["code"], -32001)
		self.assertEqual([(d["reason"], d["code"]) for d in denied], [("scope_missing", -32001)])

	def test_the_route_audits_a_session_and_a_missing_mcp_read_scope(self):
		_make("a")
		message = _call("skills/list")
		for ctx, reason in (
			(_ctx(mode=AuthMode.SESSION), "session_refused"),
			(_ctx(scopes=["skills:read"]), "scope_missing"),
		):
			with patch("huf.ai.external.dispatch.audit.emit") as emit, patch(
				"huf.ai.external.dispatch._read_body", return_value=(message, None)
			):
				reply = dispatch.handle_mcp_request(ctx)
			self.assertEqual(reply["error"]["code"], -32001)
			self.assertEqual([d["reason"] for d in self._denials(emit)], [reason])

	def test_a_successful_call_is_not_a_denial_and_no_event_carries_content(self):
		_make("a", instructions="TOP-SECRET-BODY", files={"references/a.md": "FILE-SECRET"})
		with patch("huf.ai.external.skill_methods.audit.emit") as emit:
			self._ok(_ctx(), "skills/get", uri=f"{NS}/l4b-a/SKILL.md")
			self._ok(_ctx(), "resources/read", uri=f"{NS}/l4b-a/references/a.md")
			self._err(_ctx(), "resources/read", uri=f"{NS}/l4b-a/references/b.md")
		self.assertEqual(len(self._denials(emit)), 1)
		self.assertNotIn("SECRET", repr(emit.call_args_list))

	def test_a_long_probe_uri_is_cut_in_the_log(self):
		_error, denied = self._refused("resources/read", uri=f"{NS}/" + "a" * 1500)
		self.assertEqual(len(denied[0]["uri"]), skill_methods.URI_LOG_CHARS)

	def test_a_flag_off_refusal_is_audited(self):
		with patch.dict(frappe.conf, {"huf_mcp_publish_skills": 0}):
			_error, denied = self._refused("skills/list")
		self.assertEqual([d["reason"] for d in denied], ["skills_disabled"])

	# ------------------------------------------------------------ one row per file read
	def test_reading_many_files_does_not_rebuild_the_skill_each_time(self):
		files = {f"references/f{i}.md": f"body {i}" for i in range(12)}
		_make("a", files=files)
		self._list_all(_ctx())  # builds and caches the table once
		real = catalog.build_files
		with patch.object(catalog, "build_files", side_effect=real) as built:
			for i in range(12):
				text = self._ok(_ctx(), "resources/read", uri=f"{NS}/l4b-a/references/f{i}.md")
				self.assertEqual(text["contents"][0]["text"], f"body {i}")
		self.assertEqual(built.call_count, 0)

	def test_skill_md_is_still_rendered_and_matches_its_listed_digest(self):
		_make("a", files={"references/a.md": "A"})
		entry = self._list_all(_ctx())[0]
		listed = next(r for r in entry["resources"] if r["uri"].endswith("/SKILL.md"))
		text = self._ok(_ctx(), "resources/read", uri=listed["uri"])["contents"][0]["text"]
		self.assertEqual(catalog.sha256_digest(text.encode("utf-8")), listed["digest"])

	def test_an_edited_row_is_read_fresh_and_the_stale_table_is_dropped(self):
		doc = _make("a", files={"references/a.md": "one"})
		self._list_all(_ctx())
		frappe.db.set_value("Skill File", {"parent": doc.name}, "content", "two!")  # modified not bumped
		text = self._ok(_ctx(), "resources/read", uri=f"{NS}/l4b-a/references/a.md")["contents"][0]["text"]
		self.assertEqual(text, "two!")
		listed = next(
			r for e in self._list_all(_ctx()) for r in e["resources"] if r["uri"].endswith("a.md")
		)
		self.assertEqual(listed["digest"], catalog.sha256_digest(b"two!"))

	def test_visibility_is_still_recomputed_on_every_read(self):
		doc = _make("a", files={"references/a.md": "A"})
		uri = f"{NS}/l4b-a/references/a.md"
		self.assertEqual(self._ok(_ctx(), "resources/read", uri=uri)["contents"][0]["text"], "A")
		frappe.db.delete("MCP Capability Client", {"parent": doc.name, "parenttype": "Skill"})
		self.assertEqual(self._err(_ctx(), "resources/read", uri=uri)["message"], UNKNOWN)
		self.assertEqual(self._err(_ctx(user=base.OUTSIDER, key="other"), "resources/read", uri=uri)["message"], UNKNOWN)

	def test_a_file_that_is_not_in_the_table_is_unknown(self):
		_make("a", files={"references/a.md": "A"})
		for rel in ("references/zzz.md", "references", "SKILL.mdx"):
			self.assertEqual(
				self._err(_ctx(), "resources/read", uri=f"{NS}/l4b-a/{rel}")["message"], UNKNOWN, rel
			)


# The inherited L4b tests run in their own module; here only the F5 cases run.
for _name in dir(base.SkillPublishingCase):
	if _name.startswith("test_") and _name not in vars(F5Case):
		setattr(F5Case, _name, None)
