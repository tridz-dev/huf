# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Import, refresh and approval of skills fetched from an MCP server.

Most cases patch the ``huf.ai.mcp_support.resources`` calls the importer uses, so the trust
rules are tested without a network. ``TestMcpSkillImportAgainstFixture`` runs the same import
against the real fixture server (``huf/ai/tests/fixtures/skill_mcp_server.py``) in both shapes.
"""

import hashlib
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from unittest import mock

import frappe
import yaml
from frappe.tests import IntegrationTestCase

from huf.ai.mcp_support import resources
from huf.ai.skills import api
from huf.ai.skills.mcp_skills import snapshot as mcp_snapshot, source as mcp_source
from huf.ai.skills.importer import SkillImportError

SERVER = "h3-mcp-test"
NS_SERVER = "h3-mcp-ns-test"
LIMITED_USER = "h3-mcp-limited@example.com"
MANAGER_USER = "h3-mcp-manager@example.com"
URI = "skill://acme/h3-docs/SKILL.md"
FIXTURE = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "skill_mcp_server.py"
FIXTURE_SERVER = "h3-mcp-fixture"


def _digest(text: str) -> str:
	return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


def _skill_md(name="h3-docs", body="# Docs\nRead references/api.md.\n", extra="", description="Docs skill."):
	return f"---\nname: {name}\ndescription: {description}\n{extra}---\n\n{body}"


class FakeServer:
	"""What the patched resource calls serve. ``files`` maps a relative path to (text, mime)."""

	def __init__(
		self, name="h3-docs", skill_md=None, files=None, digests=True, mode="sep2640", frontmatter=True
	):
		self.name = name
		self.prefix = f"skill://acme/{name}/"
		self.skill_md = skill_md if skill_md is not None else _skill_md(name)
		self.files = files if files is not None else {"references/api.md": ("# API\nv1\n", "text/markdown")}
		self.digests = digests
		self.mode = mode
		self.frontmatter = frontmatter
		self.fail_on: set[str] = set()
		self.reads: list[tuple[str, str]] = []  # (server doc name, uri)
		self.declared_digest_overrides: dict[str, str] = {}
		self.snapshot_calls = 0

	@property
	def uri(self):
		return self.prefix + "SKILL.md"

	def entry(self):
		everything = {"SKILL.md": (self.skill_md, "text/markdown"), **self.files}
		rows = []
		for rel, (text, mime) in sorted(everything.items()):
			uri = self.prefix + rel
			body = text if text is not None else ""  # None stands for binary content
			digest = self.declared_digest_overrides.get(rel) or (_digest(body) if self.digests else None)
			rows.append(resources.SkillFile(uri, rel, len(body.encode()), digest, mime))
		fm = None
		if self.frontmatter:
			head = self.skill_md.split("---", 2)[1]
			fm = yaml.safe_load(head)
		return resources.SkillEntry(
			uri=self.uri,
			skill_path=f"acme/{self.name}",
			name=self.name,
			description="Docs skill.",
			frontmatter=fm,
			files=rows,
			discovery_mode=self.mode,
		)

	def get_skill(self, server_doc, uri):
		self.reads.append((server_doc.name, uri))
		if uri != self.uri:
			raise resources.SkillNotFound(f"no skill at {uri}")
		return self.entry()

	def read_text_resource(self, server_doc, uri, max_bytes=262144):
		self.reads.append((server_doc.name, uri))
		rel = uri[len(self.prefix) :]
		if rel in self.fail_on:
			raise Exception("connection dropped")
		if rel == "SKILL.md":
			return self.skill_md
		text, _mime = self.files[rel]
		if text is None:
			raise resources.NotTextResource(f"{uri} is not a text resource.")
		if len(text.encode()) > max_bytes:
			raise resources.ResourceTooLarge(f"{uri} is too large.")
		return text

	def discover_skills(self, server_doc):
		self.reads.append((server_doc.name, "discover"))
		return [self.entry()]

	def read_skill_snapshot(self, server_doc, uri, plan=None, *, max_file_bytes=262144, **_kwargs):
		"""The batch call the importer makes, served from the same fake (no session, no network)."""
		self.snapshot_calls += 1
		entry = self.get_skill(server_doc, uri)
		data = resources.SkillSnapshotData(entry=entry)
		if not entry.supported or entry.uri != uri:
			return data
		data.skill_md = self.read_text_resource(server_doc, entry.uri, max_file_bytes)
		wanted = plan(entry, data.skill_md) if plan else [f for f in entry.files if f.uri != entry.uri]
		for item in wanted:
			try:
				data.texts[item.uri] = self.read_text_resource(server_doc, item.uri, max_file_bytes)
			except resources.NotTextResource:
				data.skipped[item.uri] = "not_text"
			except resources.ResourceTooLarge:
				data.skipped[item.uri] = "too_large"
		return data

	def patch(self):
		stack = mock.patch.multiple(
			resources,
			get_skill=self.get_skill,
			read_text_resource=self.read_text_resource,
			discover_skills=self.discover_skills,
			read_skill_snapshot=self.read_skill_snapshot,
		)
		return stack


def _skill(skill_name):
	name = frappe.db.get_value("Skill", {"skill_name": skill_name}, "name")
	return frappe.get_doc("Skill", name) if name else None


def _free_port() -> int:
	with socket.socket() as sock:
		sock.bind(("127.0.0.1", 0))
		return sock.getsockname()[1]


class McpSkillTestCase(IntegrationTestCase):
	extra_skill_names = ("h3-docs", "h3-collide", "h3-ns-h3-docs", "h3-mcp-test-h3-docs", "h3-fixture-use")

	def setUp(self):
		frappe.set_user("Administrator")
		self._cleanup()
		for server_name, namespace in ((SERVER, None), (NS_SERVER, "h3ns")):
			frappe.get_doc(
				{
					"doctype": "MCP Server",
					"server_name": server_name,
					"enabled": 1,
					"transport_type": "http",
					"server_url": "http://127.0.0.1:9/mcp",
					"auth_type": "none",
					"tool_namespace": namespace,
				}
			).insert(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: test fixtures must survive the importer's own rollback

	def tearDown(self):
		frappe.set_user("Administrator")
		self._cleanup()

	def _cleanup(self):
		names = set(
			frappe.get_all("Skill", filters={"source_mcp_server": ["like", "h3-mcp-%"]}, pluck="name")
		)
		for skill_name in self.extra_skill_names:
			found = frappe.db.get_value("Skill", {"skill_name": skill_name}, "name")
			if found:
				names.add(found)
		for name in names:
			frappe.delete_doc("Skill", name, force=True, ignore_permissions=True)
		for server_name in (SERVER, NS_SERVER, FIXTURE_SERVER):
			if frappe.db.exists("MCP Server", server_name):
				frappe.delete_doc("MCP Server", server_name, force=True, ignore_permissions=True)
		frappe.db.delete("Skill Import Log", {"source_url": ["like", "h3-mcp-%"]})
		frappe.db.commit()  # nosemgrep: test fixtures must survive the importer's own rollback

	def make_user(self, email, roles=()):
		if not frappe.db.exists("User", email):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": email,
					"first_name": "H3",
					"user_type": "System User" if roles else "Website User",
					"send_welcome_email": 0,
				}
			).insert(ignore_permissions=True)
		user = frappe.get_doc("User", email)
		for role in roles:
			if frappe.db.exists("Role", role):
				user.add_roles(role)
		frappe.db.commit()  # nosemgrep: test fixtures must survive the importer's own rollback

	def import_it(self, fake, server=SERVER, **kwargs):
		with fake.patch():
			return mcp_source.import_mcp_skill(server, fake.uri, **kwargs)

	def _delete_figma(self):
		for name in frappe.get_all("Skill", filters={"source_mcp_server": FIXTURE_SERVER}, pluck="name"):
			frappe.delete_doc("Skill", name, force=True, ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: test fixtures must survive the importer's own rollback

	def fixture_calls(self) -> list[str]:
		"""The JSON-RPC methods the fixture server has answered so far."""
		return json.loads(urllib.request.urlopen(f"{self.fixture_base}/_calls", timeout=5).read())

	def start_fixture(self, shape, **env):
		"""Run the fixture MCP server (extra ``SKILL_MCP_*`` settings via ``env``) and add its record."""
		port = _free_port()
		proc = subprocess.Popen(
			[sys.executable, "-I", str(FIXTURE), str(port)],
			env=dict(os.environ, SKILL_MCP_SHAPE=shape, **env),
			stdout=subprocess.DEVNULL,
			stderr=subprocess.DEVNULL,
		)
		self.addCleanup(lambda: (proc.terminate(), proc.wait(timeout=5)))
		base = self.fixture_base = f"http://127.0.0.1:{port}"
		for _attempt in range(100):
			try:
				urllib.request.urlopen(f"{base}/_calls", timeout=1).read()
				break
			except OSError:
				time.sleep(0.05)
		else:
			self.fail("fixture MCP server did not start")
		frappe.get_doc(
			{
				"doctype": "MCP Server",
				"server_name": FIXTURE_SERVER,
				"enabled": 1,
				"transport_type": "http",
				"server_url": f"{base}/mcp",
				"auth_type": "none",
				"timeout_seconds": 10,
			}
		).insert(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: test fixtures must survive the importer's own rollback


class TestMcpSkillImport(McpSkillTestCase):
	# ---- import ----------------------------------------------------------------

	def test_import_creates_a_draft_with_files_and_provenance(self):
		fake = FakeServer()
		result = self.import_it(fake)

		doc = _skill("h3-docs")
		self.assertEqual(result["skill"], doc.name)
		self.assertEqual(doc.status, "Draft")
		self.assertEqual(doc.source_type, "MCP")
		self.assertEqual(doc.source_mcp_server, SERVER)
		self.assertEqual(doc.source_url, fake.uri)
		self.assertEqual(doc.discovery_mode, "sep2640")
		self.assertTrue(doc.source_digest.startswith("sha256:"))
		self.assertFalse(doc.auto_load)
		self.assertIn("Read references/api.md", doc.instructions)
		self.assertEqual(
			[(r.file_path, r.content) for r in doc.skill_files], [("references/api.md", "# API\nv1\n")]
		)
		self.assertEqual(doc.skill_files[0].digest, _digest("# API\nv1\n"))
		self.assertEqual([r.mcp_server for r in doc.skill_mcp_servers], [SERVER])
		self.assertEqual(result["status"], "Draft")

	def test_link_server_can_be_turned_off(self):
		self.import_it(FakeServer(), link_server=0)
		self.assertEqual(len(_skill("h3-docs").skill_mcp_servers), 0)

	def test_digests_are_computed_when_the_server_gives_none(self):
		self.import_it(FakeServer(digests=False, mode="index", frontmatter=False))
		doc = _skill("h3-docs")
		self.assertEqual(doc.skill_files[0].digest, _digest("# API\nv1\n"))
		self.assertEqual(doc.discovery_mode, "index")

	def test_digest_mismatch_is_refused_and_nothing_is_written(self):
		fake = FakeServer()
		fake.declared_digest_overrides["references/api.md"] = _digest("something else")
		with self.assertRaises(SkillImportError):
			self.import_it(fake)
		self.assertIsNone(_skill("h3-docs"))

	def test_skill_md_digest_mismatch_is_refused(self):
		fake = FakeServer()
		fake.declared_digest_overrides["SKILL.md"] = _digest("tampered")
		with self.assertRaises(SkillImportError):
			self.import_it(fake)
		self.assertIsNone(_skill("h3-docs"))

	def test_frontmatter_that_differs_from_the_entry_is_refused(self):
		fake = FakeServer()
		real_entry = fake.entry

		def lying_entry():
			entry = real_entry()
			entry.frontmatter = {**entry.frontmatter, "description": "Something else entirely."}
			return entry

		fake.entry = lying_entry
		with self.assertRaises(SkillImportError):
			self.import_it(fake)
		self.assertIsNone(_skill("h3-docs"))

	def test_a_failed_fetch_leaves_no_half_written_skill(self):
		fake = FakeServer(
			files={
				"references/a.md": ("# A\n", "text/markdown"),
				"references/b.md": ("# B\n", "text/markdown"),
			}
		)
		fake.fail_on.add("references/b.md")
		with self.assertRaises(SkillImportError):
			self.import_it(fake)
		self.assertIsNone(_skill("h3-docs"))
		self.assertFalse(frappe.db.exists("Skill", {"source_mcp_server": SERVER}))
		log = frappe.get_all(
			"Skill Import Log", filters={"source_url": ["like", f"{SERVER}:%"]}, fields=["status"]
		)
		self.assertEqual([row.status for row in log], ["Error"])

	def test_huf_block_and_allowed_tools_are_ignored(self):
		extra = (
			"allowed-tools: Bash, Read\n"
			"huf:\n  tools:\n    - tool_name: anything\n  knowledge:\n    - source_name: anything\n"
			"  mcp_servers:\n    - server_name: " + NS_SERVER + "\n  category: Sneaky\n  auto_load: true\n"
		)
		fake = FakeServer(skill_md=_skill_md(extra=extra))
		result = self.import_it(fake)

		doc = _skill("h3-docs")
		self.assertEqual(len(doc.skill_tools), 0)
		self.assertEqual(len(doc.skill_knowledge), 0)
		self.assertEqual(len(doc.skill_prompts), 0)
		# Only the opt-in link to the source server; the huf: block named a different server.
		self.assertEqual([r.mcp_server for r in doc.skill_mcp_servers], [SERVER])
		self.assertFalse(doc.skill_category)
		self.assertFalse(doc.auto_load)
		self.assertEqual(doc.status, "Draft")
		joined = " ".join(result["warnings"])
		self.assertIn("huf", joined)
		self.assertIn("allowed-tools", joined)
		self.assertFalse(frappe.db.exists("Skill Category", "Sneaky"))

	def test_disable_model_invocation_warns_and_keeps_auto_load_off(self):
		result = self.import_it(FakeServer(skill_md=_skill_md(extra="disable-model-invocation: true\n")))
		self.assertFalse(_skill("h3-docs").auto_load)
		self.assertTrue(any("disable-model-invocation" in w for w in result["warnings"]))

	def test_non_text_files_are_skipped_with_warnings_in_the_import_log(self):
		fake = FakeServer(
			files={
				"references/api.md": ("# API\n", "text/markdown"),
				"scripts/run.py": ("print('hi')\n", "text/x-python"),
				"assets/logo.png": (None, "image/png"),
				"references/blob.txt": (None, "text/plain"),
			}
		)
		result = self.import_it(fake)

		doc = _skill("h3-docs")
		self.assertEqual([r.file_path for r in doc.skill_files], ["references/api.md"])
		skipped = {row["file_path"] for row in result["files_skipped"]}
		self.assertEqual(skipped, {"scripts/run.py", "assets/logo.png", "references/blob.txt"})
		# The image and the script are never even fetched.
		fetched = {uri for _server, uri in fake.reads}
		self.assertNotIn(fake.prefix + "scripts/run.py", fetched)
		self.assertNotIn(fake.prefix + "assets/logo.png", fetched)
		log = frappe.get_all(
			"Skill Import Log",
			filters={"skill": doc.name},
			fields=["status", "warnings"],
		)
		self.assertEqual(len(log), 1)
		self.assertIn("scripts/run.py", log[0].warnings)
		self.assertIn("assets/logo.png", log[0].warnings)

	def test_oversized_text_file_is_skipped_not_stored(self):
		big = "x" * (256 * 1024 + 1)
		fake = FakeServer(
			files={"references/big.md": (big, "text/markdown"), "references/ok.md": ("ok\n", "text/markdown")}
		)
		result = self.import_it(fake)
		self.assertEqual([r.file_path for r in _skill("h3-docs").skill_files], ["references/ok.md"])
		self.assertEqual([r["file_path"] for r in result["files_skipped"]], ["references/big.md"])

	def test_unknown_size_cannot_bypass_the_caps(self):
		big = "x" * (256 * 1024 + 1)
		fake = FakeServer(
			files={"references/big.md": (big, "text/markdown")}, digests=False, frontmatter=False
		)
		real_entry = fake.entry

		def sizeless():
			entry = real_entry()
			for f in entry.files:
				f.size = None
			return entry

		fake.entry = sizeless
		result = self.import_it(fake)
		self.assertEqual(len(_skill("h3-docs").skill_files), 0)
		self.assertEqual([r["file_path"] for r in result["files_skipped"]], ["references/big.md"])

	def test_total_size_over_the_site_cap_is_refused(self):
		fake = FakeServer(files={f"references/f{i}.md": ("y" * 1000, "text/markdown") for i in range(4)})
		with mock.patch.object(mcp_snapshot, "get_skill_files_total_limit", return_value=2500):
			with self.assertRaises(SkillImportError):
				self.import_it(fake)
		self.assertIsNone(_skill("h3-docs"))

	def test_unsupported_entry_is_refused(self):
		fake = FakeServer()
		real_entry = fake.entry

		def dynamic():
			entry = real_entry()
			entry.unsupported_reason = "dynamic"
			return entry

		fake.entry = dynamic
		with self.assertRaises(SkillImportError):
			self.import_it(fake)

	def test_importing_the_same_skill_twice_points_to_refresh(self):
		fake = FakeServer()
		self.import_it(fake)
		with self.assertRaises(SkillImportError):
			self.import_it(fake)
		self.assertEqual(frappe.db.count("Skill", {"source_mcp_server": SERVER}), 1)

	def test_invalid_frontmatter_is_refused(self):
		with self.assertRaises(SkillImportError):
			self.import_it(FakeServer(skill_md=_skill_md(description=""), frontmatter=False))
		with self.assertRaises(SkillImportError):
			self.import_it(FakeServer(skill_md="no frontmatter here", frontmatter=False))

	# ---- names -----------------------------------------------------------------

	def test_name_collision_with_an_app_provided_skill_is_namespaced_and_original_untouched(self):
		app_skill = frappe.get_doc(
			{
				"doctype": "Skill",
				"skill_name": "h3-docs",
				"title": "App docs",
				"description": "From an app",
				"instructions": "ORIGINAL",
				"status": "Active",
				"source_type": "App Provided",
				"provider_app": "huf",
			}
		).insert(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: test fixtures must survive the importer's own rollback
		before = (str(app_skill.modified), app_skill.instructions, len(app_skill.skill_files))

		result = self.import_it(FakeServer())

		self.assertEqual(result["skill"], "h3-mcp-test-h3-docs")
		self.assertTrue(any("h3-mcp-test-h3-docs" in w for w in result["warnings"]))
		app_skill.reload()
		self.assertEqual(
			(str(app_skill.modified), app_skill.instructions, len(app_skill.skill_files)), before
		)
		self.assertEqual(app_skill.source_type, "App Provided")
		self.assertEqual(frappe.db.get_value("Skill", result["skill"], "source_type"), "MCP")

	def test_name_collision_with_a_git_skill_is_namespaced_and_original_untouched(self):
		git_skill = frappe.get_doc(
			{
				"doctype": "Skill",
				"skill_name": "h3-docs",
				"title": "Git docs",
				"description": "From git",
				"instructions": "GIT ORIGINAL",
				"status": "Active",
				"source_type": "Git",
				"source_url": "https://github.com/example/skills",
			}
		).insert(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: test fixtures must survive the importer's own rollback
		modified = str(git_skill.modified)

		result = self.import_it(FakeServer())

		self.assertEqual(result["skill"], "h3-mcp-test-h3-docs")
		git_skill.reload()
		self.assertEqual(
			(git_skill.instructions, str(git_skill.modified), git_skill.status),
			("GIT ORIGINAL", modified, "Active"),
		)

	def test_tool_namespace_prefixes_the_name(self):
		result = self.import_it(FakeServer(), server=NS_SERVER)
		self.assertEqual(result["skill"], "h3ns-h3-docs")
		self.assertIsNone(_skill("h3-docs"))
		frappe.delete_doc("Skill", "h3ns-h3-docs", force=True, ignore_permissions=True)

	def test_a_namespaced_name_that_is_also_taken_by_another_origin_is_refused(self):
		frappe.get_doc(
			{
				"doctype": "Skill",
				"skill_name": "h3-mcp-test-h3-docs",
				"title": "Squatter",
				"description": "Local",
				"instructions": "LOCAL",
				"status": "Active",
				"source_type": "Local",
			}
		).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "Skill",
				"skill_name": "h3-docs",
				"title": "Git docs",
				"description": "From git",
				"instructions": "GIT",
				"source_type": "Git",
			}
		).insert(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: test fixtures must survive the importer's own rollback
		with self.assertRaises(SkillImportError):
			self.import_it(FakeServer())
		self.assertEqual(_skill("h3-mcp-test-h3-docs").instructions, "LOCAL")
		self.assertEqual(_skill("h3-docs").instructions, "GIT")

	def test_another_mcp_origin_is_not_overwritten_either(self):
		first = FakeServer()
		self.import_it(first)
		other = FakeServer(skill_md=_skill_md(body="OTHER ORIGIN\n"))
		other.prefix = "skill://other/h3-docs/"
		result = self.import_it(other)
		self.assertEqual(result["skill"], "h3-mcp-test-h3-docs")
		self.assertIn("Read references/api.md", _skill("h3-docs").instructions)

	# ---- permissions -------------------------------------------------------------

	def test_users_without_skill_create_and_mcp_read_are_refused(self):
		self.make_user(LIMITED_USER)
		self.make_user(MANAGER_USER, roles=("Huf Manager",))
		fake = FakeServer()
		self.import_it(fake)  # something to refresh, as the admin
		skill = _skill("h3-docs").name
		reads_before = len(fake.reads)
		for user in ("Guest", LIMITED_USER, MANAGER_USER):
			frappe.set_user(user)
			with fake.patch():
				with self.assertRaises(frappe.PermissionError):
					api.discover_mcp_skills(SERVER)
				with self.assertRaises(frappe.PermissionError):
					api.import_mcp_skill(SERVER, fake.uri)
				with self.assertRaises(frappe.PermissionError):
					api.refresh_mcp_skill(skill, apply=1, force=1)
		frappe.set_user("Administrator")
		self.assertEqual(_skill("h3-docs").status, "Draft")
		self.assertEqual(len(fake.reads), reads_before)  # refused before any read

	def test_mutating_endpoints_accept_post_only(self):
		"""Import and refresh write records, so a GET request must not reach them."""
		for fn in (
			api.import_mcp_skill,
			api.refresh_mcp_skill,
			mcp_source.import_mcp_skill,
			mcp_source.refresh_mcp_skill,
		):
			self.assertEqual(list(frappe.allowed_http_methods_for_whitelisted_func[fn]), ["POST"], fn.__name__)

	def test_disabled_or_missing_server_is_refused(self):
		frappe.db.set_value("MCP Server", SERVER, "enabled", 0)
		with self.assertRaises(SkillImportError):
			self.import_it(FakeServer())
		with self.assertRaises(SkillImportError):
			mcp_source.discover_mcp_skills("h3-mcp-does-not-exist")

	# ---- discovery -----------------------------------------------------------------

	def test_discover_lists_entries_and_marks_already_imported(self):
		fake = FakeServer()
		with fake.patch():
			first = mcp_source.discover_mcp_skills(SERVER)
		self.assertEqual(first["already_imported"], {})
		self.assertEqual(first["skills"][0]["uri"], fake.uri)
		self.assertEqual(first["skills"][0]["file_count"], 2)
		self.assertEqual(first["skills"][0]["text_file_count"], 1)

		self.import_it(fake)
		with fake.patch():
			second = api.discover_mcp_skills(SERVER)
		self.assertEqual(second["already_imported"], {fake.uri: "h3-docs"})
		json.dumps(second)

	# ---- refresh ---------------------------------------------------------------------

	def _imported(self, fake=None):
		fake = fake or FakeServer()
		self.import_it(fake)
		return fake, _skill("h3-docs")

	def test_refresh_with_no_change_is_a_no_op(self):
		fake, doc = self._imported()
		before = (doc.modified, doc.last_refreshed, doc.source_digest, doc.status)
		with fake.patch():
			result = mcp_source.refresh_mcp_skill(doc.name, apply=1)
		self.assertEqual((result["changed"], result["applied"]), (False, False))
		doc.reload()
		self.assertEqual((doc.modified, doc.last_refreshed, doc.source_digest, doc.status), before)

	def test_refresh_shows_a_diff_and_writes_nothing_until_apply(self):
		fake, doc = self._imported()
		doc.status = "Active"
		doc.save(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: test fixtures must survive the importer's own rollback
		fake.files = {
			"references/api.md": ("# API\nv2\n", "text/markdown"),
			"references/new.md": ("# New\n", "text/markdown"),
		}
		fake.skill_md = _skill_md(body="# Docs\nChanged.\n")

		with fake.patch():
			preview = api.refresh_mcp_skill(doc.name)
		self.assertTrue(preview["changed"])
		self.assertFalse(preview["applied"])
		self.assertEqual(preview["diff"]["added"], ["references/new.md"])
		self.assertEqual(preview["diff"]["changed"], ["references/api.md"])
		self.assertEqual(preview["diff"]["removed"], [])
		self.assertTrue(preview["diff"]["instructions_changed"])
		self.assertIn("+v2", preview["diff"]["diffs"]["references/api.md"])
		doc.reload()
		self.assertIn("Read references/api.md", doc.instructions)
		self.assertEqual([r.content for r in doc.skill_files], ["# API\nv1\n"])
		self.assertEqual(doc.status, "Active")

		with fake.patch():
			applied = api.refresh_mcp_skill(doc.name, apply=1)
		self.assertTrue(applied["applied"])
		self.assertTrue(applied["reset_to_draft"])
		doc.reload()
		self.assertIn("Changed.", doc.instructions)
		self.assertEqual(
			sorted((r.file_path, r.content) for r in doc.skill_files),
			[("references/api.md", "# API\nv2\n"), ("references/new.md", "# New\n")],
		)
		self.assertEqual(doc.status, "Draft")
		self.assertTrue(
			frappe.get_all(
				"Comment",
				filters={
					"reference_doctype": "Skill",
					"reference_name": doc.name,
					"content": ["like", "%Refreshed from MCP server%"],
				},
			)
		)

		# And the next refresh sees nothing new.
		with fake.patch():
			again = mcp_source.refresh_mcp_skill(doc.name, apply=1)
		self.assertFalse(again["changed"])

	def test_refresh_reports_removed_files(self):
		fake, doc = self._imported()
		fake.files = {}
		with fake.patch():
			preview = mcp_source.refresh_mcp_skill(doc.name)
		self.assertEqual(preview["diff"]["removed"], ["references/api.md"])

	def test_local_edits_block_refresh_without_force(self):
		fake, doc = self._imported()
		self.assertFalse(mcp_source._local_edits(doc))
		doc.instructions = doc.instructions + "\nLOCAL NOTE"
		doc.save(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: test fixtures must survive the importer's own rollback
		fake.files = {"references/api.md": ("# API\nv2\n", "text/markdown")}

		with fake.patch():
			preview = mcp_source.refresh_mcp_skill(doc.name)
			self.assertTrue(preview["local_edits"])
			with self.assertRaises(SkillImportError):
				mcp_source.refresh_mcp_skill(doc.name, apply=1)
		doc.reload()
		self.assertIn("LOCAL NOTE", doc.instructions)
		self.assertEqual(doc.skill_files[0].content, "# API\nv1\n")

		with fake.patch():
			forced = mcp_source.refresh_mcp_skill(doc.name, apply=1, force=1)
		self.assertTrue(forced["applied"])
		doc.reload()
		self.assertNotIn("LOCAL NOTE", doc.instructions)
		self.assertEqual(doc.skill_files[0].content, "# API\nv2\n")

	def test_a_locally_edited_supporting_file_also_blocks_refresh(self):
		fake, doc = self._imported()
		doc.skill_files[0].content = "# API\nedited by hand\n"
		doc.save(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: test fixtures must survive the importer's own rollback
		fake.skill_md = _skill_md(body="# Docs\nChanged.\n")
		with fake.patch():
			with self.assertRaises(SkillImportError):
				mcp_source.refresh_mcp_skill(doc.name, apply=1)

	def test_refresh_only_reads_the_stored_origin(self):
		fake, doc = self._imported()
		fake.reads.clear()
		with fake.patch():
			mcp_source.refresh_mcp_skill(doc.name)
		self.assertTrue(fake.reads)
		self.assertEqual(
			{(server, uri) for server, uri in fake.reads if uri == fake.uri}, {(SERVER, fake.uri)}
		)
		self.assertEqual({server for server, _uri in fake.reads}, {SERVER})

	def test_refresh_refuses_a_skill_that_did_not_come_from_mcp(self):
		frappe.get_doc(
			{
				"doctype": "Skill",
				"skill_name": "h3-collide",
				"title": "Local",
				"description": "x",
				"instructions": "x",
				"source_type": "Local",
			}
		).insert(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: test fixtures must survive the importer's own rollback
		with self.assertRaises(SkillImportError):
			mcp_source.refresh_mcp_skill("h3-collide", apply=1, force=1)

	def test_a_failed_refresh_fetch_changes_nothing(self):
		fake, doc = self._imported()
		fake.files = {"references/api.md": ("# API\nv2\n", "text/markdown")}
		fake.fail_on.add("references/api.md")
		with fake.patch():
			with self.assertRaises(SkillImportError):
				mcp_source.refresh_mcp_skill(doc.name, apply=1)
		doc.reload()
		self.assertEqual(doc.skill_files[0].content, "# API\nv1\n")

	def test_refresh_digest_mismatch_is_refused(self):
		fake, doc = self._imported()
		fake.files = {"references/api.md": ("# API\nv2\n", "text/markdown")}
		fake.declared_digest_overrides["references/api.md"] = _digest("not v2")
		with fake.patch():
			with self.assertRaises(SkillImportError):
				mcp_source.refresh_mcp_skill(doc.name, apply=1)


class TestMcpSkillImportAgainstFixture(McpSkillTestCase):
	"""The same import against the real fixture MCP server, over streamable HTTP."""

	def test_legacy_shape_imports_with_computed_digests(self):
		self.start_fixture("legacy")
		self.addCleanup(self._delete_figma)
		found = mcp_source.discover_mcp_skills(FIXTURE_SERVER)
		by_name = {row["name"]: row for row in found["skills"]}
		self.assertEqual(set(by_name), {"figma-use", "figma-generate-design"})
		uri = by_name["figma-use"]["uri"]

		result = mcp_source.import_mcp_skill(FIXTURE_SERVER, uri)

		doc = frappe.get_doc("Skill", result["skill"])
		self.assertEqual((doc.status, doc.source_type, doc.discovery_mode), ("Draft", "MCP", "index"))
		self.assertEqual(
			sorted(r.file_path for r in doc.skill_files), ["references/gotchas.md", "references/layout.md"]
		)
		self.assertTrue(all(r.digest.startswith("sha256:") for r in doc.skill_files))
		self.assertIn("Use Figma", doc.instructions)
		self.assertEqual(mcp_source.refresh_mcp_skill(doc.name, apply=1)["changed"], False)
		again = mcp_source.discover_mcp_skills(FIXTURE_SERVER)
		self.assertEqual(again["already_imported"], {uri: doc.name})

	def test_sep_shape_verifies_server_digests(self):
		self.start_fixture("sep")
		self.addCleanup(self._delete_figma)
		uri = "skill://figma/figma-use/SKILL.md"

		result = mcp_source.import_mcp_skill(FIXTURE_SERVER, uri)

		doc = frappe.get_doc("Skill", result["skill"])
		self.assertEqual(doc.discovery_mode, "sep2640")
		self.assertEqual(len(doc.skill_files), 2)
		self.assertEqual(mcp_source.refresh_mcp_skill(doc.name)["changed"], False)

	# ----------------------------------------------------------------- the shape Frappe v16.64 serves

	def test_frappe_shape_discovery_walks_every_page_and_skips_the_invalid_skill(self):
		self.start_fixture("frappe")

		found = mcp_source.discover_mcp_skills(FIXTURE_SERVER)

		rows = found["skills"]
		self.assertEqual(len(rows), 65)  # totals across pages; a page can be short
		self.assertTrue(all(row["supported"] and row["discovery_mode"] == "sep2640" for row in rows))
		self.assertNotIn("fx-invalid", {row["name"] for row in rows})
		self.assertEqual(self.fixture_calls().count("skills/list"), 2)

	def test_frappe_shape_stores_decoded_file_names_and_reports_what_it_skipped(self):
		self.start_fixture("frappe")
		self.addCleanup(self._delete_figma)

		notes = mcp_source.import_mcp_skill(FIXTURE_SERVER, "skill://fxapp/fx-notes/SKILL.md")
		binary = mcp_source.import_mcp_skill(FIXTURE_SERVER, "skill://fxapp/fx-binary/SKILL.md")

		self.assertEqual(sorted(notes["files_stored"]), ["references/café.md", "references/my notes.md"])
		self.assertEqual(binary["files_stored"], ["references/ok.md"])
		self.assertEqual(
			{row["file_path"]: row["reason"] for row in binary["files_skipped"]},
			{"assets/logo.png": "not a text file", "references/latin1.md": "not a text file"},
		)
		doc = frappe.get_doc("Skill", notes["skill"])
		self.assertEqual(doc.discovery_mode, "sep2640")
		self.assertEqual(mcp_source.refresh_mcp_skill(doc.name)["changed"], False)  # a no-op refresh

	def test_frappe_shape_declared_size_that_does_not_match_stops_the_import(self):
		self.start_fixture("frappe", SKILL_MCP_LIE_SIZE="1")
		self.addCleanup(self._delete_figma)

		with self.assertRaises(SkillImportError) as caught:
			mcp_source.import_mcp_skill(FIXTURE_SERVER, "skill://fxapp/fx-notes/SKILL.md")

		self.assertIn("is 11 bytes, but the server declared 12", str(caught.exception))
		self.assertIn("Nothing was imported", str(caught.exception))
		self.assertFalse(frappe.db.exists("Skill", {"source_mcp_server": FIXTURE_SERVER}))

	def test_frappe_shape_server_that_refuses_the_user_gives_a_readable_error(self):
		self.start_fixture("frappe", SKILL_MCP_FAIL="403")

		with self.assertRaises(SkillImportError) as caught:
			mcp_source.discover_mcp_skills(FIXTURE_SERVER)

		self.assertIn("HTTP 403", str(caught.exception))
		self.assertIn("System User", str(caught.exception))

	def test_a_server_record_that_points_at_this_site_is_refused(self):
		self.start_fixture("frappe")
		frappe.db.set_value("MCP Server", FIXTURE_SERVER, "server_url", f"http://{frappe.local.site}/api/v2/mcp")
		frappe.db.commit()  # nosemgrep: the guard runs in the importer's own session

		with self.assertRaises(SkillImportError) as caught:
			mcp_source.discover_mcp_skills(FIXTURE_SERVER)

		self.assertIn("own MCP endpoint", str(caught.exception))
