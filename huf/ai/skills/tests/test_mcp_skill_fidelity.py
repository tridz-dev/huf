# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Fidelity and bounds of MCP skill import.

* Text is stored exactly as fetched (Frappe's XSS sanitizer must not rewrite markup-like text), so
  digests, sizes and the local-edit baseline describe what is stored.
* Paths that cannot be stored are skipped with a warning instead of failing the import.
* The local-edit baseline lives in its own hidden field and covers every field a refresh overwrites.
* One import or refresh is ONE MCP session with a bounded number of reads in flight and an overall
  deadline.
"""

import asyncio
import hashlib
import importlib.util
import os
import time
from pathlib import Path
from unittest import mock

import frappe

from huf.ai.mcp_support import resources
from huf.ai.skills.mcp_skills import diff as mcp_diff, snapshot as mcp_snapshot, source as mcp_source
from huf.ai.skills.importer import SkillImportError, _parse_frontmatter
from huf.ai.skills.tests.test_mcp_skill_import import (
	FIXTURE,
	FIXTURE_SERVER,
	SERVER,
	FakeServer,
	McpSkillTestCase,
	_skill,
	_skill_md,
)

HOSTILE_BODY = (
	"# Types\n"
	"Pass `Array<SceneNode>` to figma.group().\n\n"
	"```tsx\n"
	'<Frame layout="auto">x</Frame>\n'
	"```\n\n"
	"a -> b && c > d, x & y\n"
)
HOSTILE_REF = 'const a: Map<string, Array<number>> = 1;\n<Frame layout="auto">x</Frame>\nif (a && b) {}\n'


def _sha(text: str) -> str:
	return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


class FidelityTestCase(McpSkillTestCase):
	extra_skill_names = (*McpSkillTestCase.extra_skill_names, "hostile-text", "bulk-skill")


class TestStoredTextEqualsFetchedText(FidelityTestCase):
	def _import_hostile(self, **kwargs):
		fake = FakeServer(
			skill_md=_skill_md(body=HOSTILE_BODY),
			files={
				"references/jsx.md": (HOSTILE_REF, "text/markdown"),
				"references/plain.md": ("# Plain\n", "text/markdown"),
			},
			**kwargs,
		)
		return fake, self.import_it(fake)

	def test_instructions_and_files_are_stored_unchanged(self):
		fake, _result = self._import_hostile()
		doc = _skill("h3-docs")

		expected_body = _parse_frontmatter(fake.skill_md)[1]
		self.assertIn("Array<SceneNode>", expected_body)
		self.assertEqual(doc.instructions, expected_body)
		stored = {row.file_path: row.content for row in doc.skill_files}
		self.assertEqual(stored["references/jsx.md"], HOSTILE_REF)
		# Read it from the database too, not only from the document that was just saved.
		self.assertEqual(
			frappe.db.get_value(
				"Skill File", {"parent": doc.name, "file_path": "references/jsx.md"}, "content"
			),
			HOSTILE_REF,
		)

	def test_stored_digest_and_size_describe_the_stored_content(self):
		self._import_hostile()
		doc = _skill("h3-docs")
		for row in doc.skill_files:
			self.assertEqual(row.digest, _sha(row.content))
			self.assertEqual(row.size, len(row.content.encode()))

	def test_there_are_no_local_edits_right_after_import_and_a_refresh_is_a_no_op(self):
		fake, _result = self._import_hostile()
		doc = _skill("h3-docs")
		self.assertFalse(mcp_source._local_edits(doc))
		self.assertEqual(doc.local_baseline, mcp_diff.doc_baseline(doc))

		with fake.patch():
			refreshed = mcp_source.refresh_mcp_skill(doc.name, apply=1)
		self.assertEqual(
			(refreshed["changed"], refreshed["applied"], refreshed["local_edits"]), (False, False, False)
		)
		self.assertEqual(frappe.get_doc("Skill", doc.name).modified, doc.modified)

	def test_a_real_change_diffs_only_what_changed_and_applies_without_force(self):
		fake, _result = self._import_hostile()
		doc = _skill("h3-docs")
		fake.files["references/jsx.md"] = (HOSTILE_REF + "// v2 <b>\n", "text/markdown")

		with fake.patch():
			preview = mcp_source.refresh_mcp_skill(doc.name)
			self.assertEqual(preview["diff"]["changed"], ["references/jsx.md"])
			self.assertEqual(preview["diff"]["added"] + preview["diff"]["removed"], [])
			self.assertFalse(preview["diff"]["instructions_changed"])
			applied = mcp_source.refresh_mcp_skill(doc.name, apply=1)

		self.assertTrue(applied["applied"])
		doc = _skill("h3-docs")
		self.assertEqual(
			{r.file_path: r.content for r in doc.skill_files}["references/jsx.md"],
			HOSTILE_REF + "// v2 <b>\n",
		)
		self.assertFalse(mcp_source._local_edits(doc))
		for row in doc.skill_files:
			self.assertEqual(row.digest, _sha(row.content))

	def test_markup_in_a_sanitised_field_cannot_make_the_skill_look_edited(self):
		# Title and description are still sanitised by Frappe; the baseline follows what is stored.
		fake = FakeServer(
			skill_md=_skill_md(description="Use for Array<T> and <script>alert(1)</script> things.")
		)
		result = self.import_it(fake)
		doc = _skill("h3-docs")
		self.assertNotIn("<script>", doc.description)
		self.assertFalse(mcp_source._local_edits(doc))
		self.assertTrue(any("description" in w for w in result["warnings"]))

		with fake.patch():
			again = mcp_source.refresh_mcp_skill(doc.name, apply=1)
		self.assertEqual((again["changed"], again["local_edits"]), (False, False))

	def test_a_255_kb_file_full_of_markup_characters_imports_and_the_skill_can_be_activated(self):
		heavy = ("<i>a</i> > b && c & d >= e\n" * 12000)[
			: 255 * 1000
		]  # has a tag, so the sanitiser would run
		fake = FakeServer(files={"references/heavy.md": (heavy, "text/markdown")})
		self.import_it(fake)

		doc = _skill("h3-docs")
		row = doc.skill_files[0]
		self.assertEqual(row.content, heavy)
		self.assertEqual(row.size, len(heavy.encode()))
		doc.status = "Active"
		doc.save(ignore_permissions=True)  # re-validates the per-file and total limits
		self.assertEqual(_skill("h3-docs").status, "Active")

	def test_the_other_importers_no_longer_lose_generics_either(self):
		# Code fields are skipped by Frappe's sanitiser (so text is kept) and are escaped when rendered
		# (print view, report view); Long Text with ignore_xss_filter was a stored-XSS sink.
		meta = frappe.get_meta("Skill")
		self.assertEqual(meta.get_field("instructions").fieldtype, "Code")
		self.assertFalse(meta.get_field("instructions").ignore_xss_filter)
		content = frappe.get_meta("Skill File").get_field("content")
		self.assertEqual((content.fieldtype, content.print_hide, content.ignore_xss_filter), ("Code", 1, 0))
		for fieldname in ("title", "description", "version", "author"):
			self.assertFalse(meta.get_field(fieldname).ignore_xss_filter)
		self.assertFalse(frappe.get_meta("Skill File").get_field("file_path").ignore_xss_filter)


class TestUnstorablePaths(FidelityTestCase):
	def test_paths_with_angle_brackets_or_over_140_characters_are_skipped_with_a_warning(self):
		long_path = "references/" + "d" * 130 + ".md"
		self.assertGreater(len(long_path), mcp_snapshot.DATA_FIELD_MAX)
		fake = FakeServer(
			files={
				"references/ok.md": ("ok\n", "text/markdown"),
				"references/<x>.md": ("angle\n", "text/markdown"),
				"references/a>b.md": ("angle\n", "text/markdown"),
				long_path: ("long\n", "text/markdown"),
				"references/" + "e" * 126 + ".md": ("exactly 140\n", "text/markdown"),
			}
		)
		result = self.import_it(fake)

		doc = _skill("h3-docs")
		kept = sorted(r.file_path for r in doc.skill_files)
		self.assertEqual(kept, sorted(["references/ok.md", "references/" + "e" * 126 + ".md"]))
		skipped = {row["file_path"] for row in result["files_skipped"]}
		self.assertEqual(skipped, {"references/<x>.md", "references/a>b.md", long_path})
		joined = "\n".join(result["warnings"])
		self.assertIn("path contains '<' or '>'", joined)
		self.assertIn("longer than 140", joined)
		# Skipped before any read: the server is never asked for them.
		fetched = {uri for _server, uri in fake.reads}
		self.assertNotIn(fake.prefix + "references/<x>.md", fetched)
		self.assertNotIn(fake.prefix + long_path, fetched)


class TestPlannerIsReusableAcrossRetries(FidelityTestCase):
	def test_running_the_planner_again_does_not_double_up_what_it_collected(self):
		from huf.ai.mcp_support.resource_types import SkillEntry, SkillFile

		prefix = "skill://acme/h3-docs/"
		skill_md = _skill_md()
		files = [
			SkillFile(prefix + "SKILL.md", "SKILL.md"),
			SkillFile(prefix + "references/ok.md", "references/ok.md", size=10, mime_type="text/markdown"),
			SkillFile(prefix + "scripts/run.py", "scripts/run.py", size=10, mime_type="text/x-python"),
		]
		entry = SkillEntry(
			uri=prefix + "SKILL.md",
			skill_path="acme/h3-docs",
			name="h3-docs",
			description=None,
			frontmatter=None,
			files=files,
			discovery_mode="index",
		)
		planner = mcp_snapshot._Planner(1_000_000)

		first = planner(entry, skill_md)
		snapshot_of_first = (list(planner.skipped), dict(planner.wanted), list(planner.warnings))
		# execute_with_mcp_session re-runs the whole operation on a transient failure.
		second = planner(entry, skill_md)

		self.assertEqual([f.uri for f in first], [prefix + "references/ok.md"])
		self.assertEqual([f.uri for f in second], [f.uri for f in first])
		self.assertEqual([row["file_path"] for row in planner.skipped], ["scripts/run.py"])
		self.assertEqual((planner.skipped, planner.wanted, planner.warnings), snapshot_of_first)

	def test_a_retry_that_sees_different_files_forgets_the_first_attempt(self):
		from huf.ai.mcp_support.resource_types import SkillEntry, SkillFile

		prefix = "skill://acme/h3-docs/"

		def entry(paths):
			return SkillEntry(
				uri=prefix + "SKILL.md",
				skill_path="acme/h3-docs",
				name="h3-docs",
				description=None,
				frontmatter=None,
				files=[SkillFile(prefix + "SKILL.md", "SKILL.md")]
				+ [SkillFile(prefix + p, p, size=1, mime_type="text/markdown") for p in paths],
				discovery_mode="index",
			)

		planner = mcp_snapshot._Planner(1_000_000)
		planner(entry(["references/a.md", "references/<x>.md"]), _skill_md())
		self.assertEqual(len(planner.skipped), 1)
		planner(entry(["references/b.md"]), _skill_md())
		self.assertEqual(planner.skipped, [])
		self.assertEqual(list(planner.wanted), [prefix + "references/b.md"])


class TestLocalBaseline(FidelityTestCase):
	def test_the_baseline_has_its_own_hidden_read_only_field_and_source_ref_stays_free(self):
		field = frappe.get_meta("Skill").get_field("local_baseline")
		self.assertEqual((field.hidden, field.read_only), (1, 1))
		self.import_it(FakeServer())
		doc = _skill("h3-docs")
		self.assertTrue(doc.local_baseline.startswith("sha256:"))
		self.assertFalse(doc.source_ref)

		doc.source_ref = "main"  # the Git importer's field; irrelevant to an MCP skill
		doc.save(ignore_permissions=True)
		self.assertFalse(mcp_source._local_edits(_skill("h3-docs")))

	def test_editing_any_field_a_refresh_overwrites_counts_as_a_local_edit(self):
		for fieldname in ("version", "author", "title", "description", "instructions"):
			with self.subTest(field=fieldname):
				self._cleanup()
				self.setUp()
				self.import_it(FakeServer())
				doc = _skill("h3-docs")
				self.assertFalse(mcp_source._local_edits(doc))
				doc.set(fieldname, (doc.get(fieldname) or "") + " edited")
				doc.save(ignore_permissions=True)
				self.assertTrue(mcp_source._local_edits(_skill("h3-docs")))

	def test_a_record_without_a_baseline_is_unknown_not_unedited(self):
		fake = FakeServer()
		self.import_it(fake)
		doc = _skill("h3-docs")
		frappe.db.set_value(
			"Skill", doc.name, {"local_baseline": "", "source_ref": ""}, update_modified=False
		)
		fake.files["references/api.md"] = ("# API\nv2\n", "text/markdown")

		with fake.patch():
			preview = mcp_source.refresh_mcp_skill(doc.name)
			self.assertTrue(preview["baseline_unknown"])
			self.assertTrue(preview["local_edits"])
			self.assertIn("baseline", preview["notice"])
			with self.assertRaises(SkillImportError):
				mcp_source.refresh_mcp_skill(doc.name, apply=1)
			self.assertIn("v1", _skill("h3-docs").skill_files[0].content)  # nothing was overwritten
			forced = mcp_source.refresh_mcp_skill(doc.name, apply=1, force=1)

		self.assertTrue(forced["applied"])
		after = _skill("h3-docs")
		self.assertIn("v2", after.skill_files[0].content)
		self.assertTrue(after.local_baseline)
		self.assertFalse(mcp_source._local_edits(after))

	def test_a_no_change_refresh_of_an_unknown_baseline_writes_nothing_but_says_so(self):
		fake = FakeServer()
		self.import_it(fake)
		doc = _skill("h3-docs")
		frappe.db.set_value("Skill", doc.name, "local_baseline", "", update_modified=False)
		with fake.patch():
			result = mcp_source.refresh_mcp_skill(doc.name, apply=1)
		self.assertEqual(
			(result["changed"], result["applied"], result["baseline_unknown"]), (False, False, True)
		)
		self.assertFalse(_skill("h3-docs").local_baseline)


# --------------------------------------------------------------------------- one session, bounded


class CountingSession:
	"""A fake ``ClientSession`` over a dict of resources. Counts reads and reads in flight."""

	def __init__(self, files: dict[str, str], read_delay: float = 0.0, declare_sizes: bool = True):
		self.server_capabilities = {"resources": {}}
		self.declare_sizes = declare_sizes
		self.files = files
		self.read_delay = read_delay
		self.reads: list[str] = []
		self.in_flight = 0
		self.max_in_flight = 0

	async def list_resources(self, cursor=None, *, params=None):
		return {
			"resources": [
				{
					"uri": uri,
					"name": uri.rsplit("/", 1)[-1],
					"mimeType": "text/markdown",
					**({"size": len(text.encode())} if self.declare_sizes else {}),
				}
				for uri, text in self.files.items()
			]
		}

	async def read_resource(self, uri):
		self.reads.append(uri)
		self.in_flight += 1
		self.max_in_flight = max(self.max_in_flight, self.in_flight)
		try:
			await asyncio.sleep(self.read_delay)
			if uri not in self.files:
				raise ValueError(f"unknown resource {uri}")
			return {"contents": [{"uri": uri, "mimeType": "text/markdown", "text": self.files[uri]}]}
		finally:
			self.in_flight -= 1


class SessionPatch:
	"""Replaces ``execute_with_mcp_session`` and counts the sessions (``initialize`` handshakes)."""

	def __init__(self, session: CountingSession):
		self.session = session
		self.sessions = 0

	async def execute(self, server_doc, operation, idempotent=True):
		self.sessions += 1
		return await operation(self.session)

	def __enter__(self):
		self._patch = mock.patch.object(resources, "execute_with_mcp_session", self.execute)
		self._patch.start()
		return self

	def __exit__(self, *exc):
		self._patch.stop()


def _bulk_files(count: int, size: int = 200) -> dict[str, str]:
	prefix = "skill://acme/h3-docs/"
	files = {prefix + "SKILL.md": _skill_md()}
	for i in range(count):
		files[f"{prefix}references/f{i:03d}.md"] = f"# File {i}\n" + "x" * size + "\n"
	return files


class TestOneSessionPerSnapshot(FidelityTestCase):
	URI = "skill://acme/h3-docs/SKILL.md"

	def test_a_300_file_skill_is_imported_and_refreshed_in_one_session_each(self):
		session = CountingSession(_bulk_files(300), read_delay=0.001)
		with SessionPatch(session) as patch:
			result = mcp_source.import_mcp_skill(SERVER, self.URI)
			self.assertEqual(len(result["files_stored"]), 300)
			self.assertEqual(patch.sessions, 1)
			# SKILL.md and 300 files, each read once; plus the one look for skill://index.json.
			self.assertEqual(sorted(session.reads), sorted(set(session.reads)))
			self.assertEqual(len(session.reads), 302)
			self.assertGreater(session.max_in_flight, 1)
			self.assertLessEqual(session.max_in_flight, resources.SNAPSHOT_CONCURRENCY)

			doc = _skill("h3-docs")
			self.assertEqual(len(doc.skill_files), 300)
			refreshed = mcp_source.refresh_mcp_skill(doc.name)
			self.assertEqual(refreshed["changed"], False)
			self.assertEqual(patch.sessions, 2)

	def test_files_of_unknown_size_are_read_one_at_a_time(self):
		session = CountingSession(_bulk_files(40), read_delay=0.001, declare_sizes=False)
		with SessionPatch(session) as patch:
			result = mcp_source.import_mcp_skill(SERVER, self.URI)
		self.assertEqual(len(result["files_stored"]), 40)
		self.assertEqual(patch.sessions, 1)
		self.assertEqual(session.max_in_flight, 1)

	def test_the_fetch_stops_once_the_total_cap_is_crossed(self):
		session = CountingSession(_bulk_files(60, size=100_000), read_delay=0.001)
		with SessionPatch(session):
			with mock.patch.object(mcp_snapshot, "get_skill_files_total_limit", return_value=1_000_000):
				with self.assertRaises(SkillImportError):
					mcp_source.import_mcp_skill(SERVER, self.URI)
		self.assertLess(len(session.reads), 30)  # not all 61
		self.assertIsNone(_skill("h3-docs"))

	def test_the_deadline_gives_a_clear_error_and_writes_nothing(self):
		session = CountingSession(_bulk_files(5), read_delay=5)
		started = time.monotonic()
		with SessionPatch(session):
			with mock.patch.dict(frappe.conf, {mcp_snapshot.FETCH_DEADLINE_CONF_KEY: 0.3}):
				with self.assertRaises(SkillImportError) as raised:
					mcp_source.import_mcp_skill(SERVER, self.URI)
		self.assertLess(time.monotonic() - started, 4)
		message = str(raised.exception)
		self.assertIn("did not deliver the skill within 0.3 seconds", message)
		self.assertIn("http_timeout", message)
		self.assertNotIn("raise huf_mcp_skill_fetch_deadline", message)
		self.assertIsNone(_skill("h3-docs"))
		self.assertFalse(frappe.db.exists("Skill", {"source_mcp_server": SERVER}))
		log = frappe.get_all(
			"Skill Import Log",
			filters={"source_url": ["like", f"{SERVER}:%"]},
			fields=["status", "error_message"],
		)
		self.assertEqual([row.status for row in log], ["Error"])

	def test_the_deadline_also_bounds_a_refresh_and_leaves_the_skill_untouched(self):
		files = _bulk_files(3)
		with SessionPatch(CountingSession(files)):
			mcp_source.import_mcp_skill(SERVER, self.URI)
		doc = _skill("h3-docs")
		slow = CountingSession(files, read_delay=5)
		with SessionPatch(slow):
			with mock.patch.dict(frappe.conf, {mcp_snapshot.FETCH_DEADLINE_CONF_KEY: 0.3}):
				with self.assertRaises(SkillImportError):
					mcp_source.refresh_mcp_skill(doc.name, apply=1, force=1)
		self.assertEqual(_skill("h3-docs").modified, doc.modified)

	def test_the_deadline_defaults_to_60_seconds_and_reads_site_config(self):
		self.assertEqual(mcp_snapshot.get_fetch_deadline(), 60.0)
		for raw, expected in ((45, 45.0), ("7.5", 7.5), (0, 60.0), (-1, 60.0), ("soon", 60.0)):
			with mock.patch.dict(frappe.conf, {mcp_snapshot.FETCH_DEADLINE_CONF_KEY: raw}):
				self.assertEqual(mcp_snapshot.get_fetch_deadline(), expected, raw)

	def test_the_deadline_stays_15_seconds_below_the_web_servers_http_timeout(self):
		# Default http_timeout is 120 (gunicorn -t, nginx proxy_read_timeout).
		with mock.patch.dict(frappe.conf, {mcp_snapshot.FETCH_DEADLINE_CONF_KEY: 600}):
			self.assertEqual(mcp_snapshot.get_fetch_deadline(), 105.0)
		with mock.patch.dict(frappe.conf, {"http_timeout": 40}):
			self.assertEqual(mcp_snapshot.get_fetch_deadline(), 25.0)  # 60 clamped to 40 - 15
		with mock.patch.dict(frappe.conf, {"http_timeout": 300, mcp_snapshot.FETCH_DEADLINE_CONF_KEY: 200}):
			self.assertEqual(mcp_snapshot.get_fetch_deadline(), 200.0)
		with mock.patch.dict(frappe.conf, {"http_timeout": 10}):
			self.assertEqual(mcp_snapshot.get_fetch_deadline(), 1.0)


class TestAgainstTheFixtureServer(FidelityTestCase):
	"""Over real streamable HTTP, counting the handshakes the server saw."""

	def _fixture_text(self, uri: str, **env) -> str:
		spec = importlib.util.spec_from_file_location("skill_fixture_probe", Path(FIXTURE))
		module = importlib.util.module_from_spec(spec)
		with mock.patch.dict(os.environ, env):
			spec.loader.exec_module(module)
		return module.FILES[uri][0]

	def test_a_300_file_skill_costs_one_handshake(self):
		self.start_fixture("sep", SKILL_MCP_BULK="300")
		self.addCleanup(self._delete_figma)
		before = self.fixture_calls().count("initialize")

		result = mcp_source.import_mcp_skill(FIXTURE_SERVER, "skill://acme/bulk-skill/SKILL.md")

		calls = self.fixture_calls()
		self.assertEqual(len(result["files_stored"]), 300)
		self.assertEqual(calls.count("initialize") - before, 1)
		self.assertEqual(calls.count("resources/read"), 301)

		doc = frappe.get_doc("Skill", result["skill"])
		before = calls.count("initialize")
		self.assertFalse(mcp_source.refresh_mcp_skill(doc.name)["changed"])
		self.assertEqual(self.fixture_calls().count("initialize") - before, 1)

	def test_markup_like_skill_text_round_trips_through_a_real_server(self):
		self.start_fixture("sep", SKILL_MCP_HOSTILE="1")
		self.addCleanup(self._delete_figma)
		base = "skill://acme/hostile-text/"

		result = mcp_source.import_mcp_skill(FIXTURE_SERVER, base + "SKILL.md")

		doc = frappe.get_doc("Skill", result["skill"])
		env = {"SKILL_MCP_HOSTILE": "1"}
		self.assertEqual(
			doc.instructions, _parse_frontmatter(self._fixture_text(base + "SKILL.md", **env))[1]
		)
		stored = {row.file_path: row for row in doc.skill_files}
		self.assertEqual(sorted(stored), ["references/heavy.md", "references/jsx.md"])
		for path, row in stored.items():
			self.assertEqual(row.content, self._fixture_text(base + path, **env))
			self.assertEqual(row.digest, _sha(row.content))
		self.assertEqual(stored["references/heavy.md"].size, 255_000)
		self.assertFalse(mcp_source._local_edits(doc))
		skipped = {row["file_path"] for row in result["files_skipped"]}
		self.assertEqual(len(skipped), 2)
		self.assertFalse(mcp_source.refresh_mcp_skill(doc.name, apply=1)["changed"])

	def test_a_slow_server_hits_the_deadline_and_nothing_is_written(self):
		self.start_fixture("sep", SKILL_MCP_READ_DELAY="3")
		self.addCleanup(self._delete_figma)
		started = time.monotonic()
		with mock.patch.dict(frappe.conf, {mcp_snapshot.FETCH_DEADLINE_CONF_KEY: 0.5}):
			with self.assertRaises(SkillImportError) as raised:
				mcp_source.import_mcp_skill(FIXTURE_SERVER, "skill://figma/figma-use/SKILL.md")
		self.assertLess(time.monotonic() - started, 8)
		self.assertIn("within 0.5 seconds", str(raised.exception))
		self.assertFalse(frappe.db.exists("Skill", {"source_mcp_server": FIXTURE_SERVER}))
