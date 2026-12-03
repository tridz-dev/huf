"""Tests for the curated catalogue (T08-PR13).

Unit classes run anywhere; the integration class needs a bench site with the plugin flags:
bench --site SITE run-tests --app huf --module huf.ai.plugins.tests.test_catalogue
"""

import hashlib
import io
import json
import os
import shutil
import tempfile
import unittest
import zipfile
from unittest import mock

import frappe

from huf.ai.plugins import catalogue as cat
from huf.ai.plugins import integration_package as ip
from huf.ai.plugins import lifecycle as lc
from huf.ai.plugins import signing

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "mini_pkg")
HOST = "raw.githubusercontent.com"
ORIGIN = "https://api.minitracker.example.com"
PUB = "acme.pub"
URL = f"https://{HOST}/acme/cat/main/_index.json"


def build_zip(pid="com.acme.catpkg", sign_with=None, mutate=None, unsigned=False, origins=None):
	"""Zip of the fixture package re-labelled as ``pid``; returns (bytes, manifest)."""
	d = tempfile.mkdtemp()
	try:
		shutil.copytree(FIXTURE, d, dirs_exist_ok=True)
		m = json.load(open(os.path.join(d, "huf-plugin.json")))
		m["id"] = pid
		m["capabilities_required"] = {"network_origins": [ORIGIN] if origins is None else origins}
		if mutate:
			mutate(d, m)
		if sign_with and not unsigned:
			files = signing.read_package_files(d)
			files.pop("huf-plugin.json", None)
			m = signing.sign_manifest(files, m, sign_with, PUB)
		json.dump(m, open(os.path.join(d, "huf-plugin.json"), "w"))
		buf = io.BytesIO()
		with zipfile.ZipFile(buf, "w") as zf:
			for root, _, names in os.walk(d):
				for n in names:
					full = os.path.join(root, n)
					zf.write(full, os.path.relpath(full, d))
		return buf.getvalue(), m
	finally:
		shutil.rmtree(d, ignore_errors=True)


def entry_for(body, m, **kw):
	e = {"id": m["id"], "type": m["type"], "version": m["version"], "archive_url": f"https://{HOST}/a/{m['id']}.zip",
		"sha256": hashlib.sha256(body).hexdigest(), "publisher": PUB}
	e.update(kw)
	return e


def index_of(*entries, revoked=None):
	return {"index_version": 2, "name": "T", "plugins": list(entries), "revoked": revoked or {}}


class TestIndexParsing(unittest.TestCase):
	def test_valid(self):
		idx = cat.parse_index(index_of(entry_for(b"x", {"id": "a.b", "type": "skill", "version": "1.0.0"})))
		self.assertEqual(len(idx["plugins"]), 1)
		self.assertEqual(idx["rejected"], [])

	def test_wrong_version_and_garbage(self):
		with self.assertRaises(cat.CatalogueError):
			cat.parse_index({"index_version": 1, "plugins": []})
		with self.assertRaises(cat.CatalogueError):
			cat.parse_index(b"not json")

	def test_bad_entries_dropped_with_reason(self):
		good = entry_for(b"x", {"id": "a.b", "type": "skill", "version": "1.0.0"})
		bad = [
			{**good, "id": "c.d", "sha256": "zz"},
			{**good, "id": "e.f", "type": "weird"},
			{**good, "id": "g.h", "archive_url": "https://evil.example.com/x.zip"},
			{**good, "id": "i.j", "archive_url": "http://github.com/x.zip"},
			{**good, "id": "k.l", "version": "nope"},
			{"id": "m.n"},
		]
		idx = cat.parse_index(index_of(good, *bad))
		self.assertEqual([p["id"] for p in idx["plugins"]], ["a.b"])
		self.assertEqual(len(idx["rejected"]), 6)

	def test_url_checks(self):
		for u in ("http://github.com/x", "https://user:pw@github.com/x", "https://evil.example.com/x", ""):
			with self.assertRaises(cat.CatalogueError):
				cat.check_url(u)
		cat.check_url("https://github.com/x")

	def test_revocation_matching(self):
		e = entry_for(b"x", {"id": "a.b", "type": "skill", "version": "1.0.0"})
		idx = cat.parse_index(index_of(e, revoked={"publishers": [PUB]}))
		self.assertTrue(cat.is_revoked(idx["plugins"][0], idx))
		idx = cat.parse_index(index_of(e, revoked={"ids": ["a.b"]}))
		self.assertTrue(cat.is_revoked(idx["plugins"][0], idx))
		idx = cat.parse_index(index_of(e, revoked={"sha256": [e["sha256"].upper()]}))
		self.assertTrue(cat.is_revoked(idx["plugins"][0], idx))
		idx = cat.parse_index(index_of(e))
		self.assertFalse(cat.is_revoked(idx["plugins"][0], idx))

	def test_install_mode_default(self):
		with mock.patch.dict(frappe.conf, {cat.CONF_MODE: "bogus"}):
			self.assertEqual(cat.install_mode(), "warn_unsigned")


class TestFetch(unittest.TestCase):
	def test_get_rejects_off_allowlist_before_network(self):
		with self.assertRaises(cat.CatalogueError):
			cat._get("https://evil.example.com/_index.json", 10)

	def test_get_size_cap_and_status(self):
		resp = mock.Mock(status_code=200)
		resp.iter_content.return_value = [b"x" * 100]
		with mock.patch("huf.ai.http_handler._http_request", return_value=resp):
			with self.assertRaises(cat.CatalogueError):
				cat._get(URL, 50)
			self.assertEqual(cat._get(URL, 500), b"x" * 100)
		resp.status_code = 404
		with mock.patch("huf.ai.http_handler._http_request", return_value=resp):
			with self.assertRaises(cat.CatalogueError):
				cat._get(URL, 500)

	def test_get_ssrf_error_is_catalogue_error_and_no_redirects(self):
		with mock.patch("huf.ai.http_handler._http_request", side_effect=ValueError("private ip")) as m:
			with self.assertRaises(cat.CatalogueError):
				cat._get(URL, 5)
		self.assertIs(m.call_args.kwargs["allow_redirects"], False)

	def test_legacy_wrapper_uses_safe_helper(self):
		from huf.ai.skills import importer

		with mock.patch.object(cat, "_get", return_value=b'{"skills": []}') as g:
			out = importer.fetch_skill_registry("https://github.com/o/r", ref="dev")
		self.assertEqual(out, {"skills": []})
		self.assertIn("/o/r/dev/_index.json", g.call_args.args[0])
		with mock.patch.object(cat, "_get", return_value=b"{bad"):
			with self.assertRaises(importer.SkillImportError):
				importer.fetch_skill_registry("https://github.com/o/r")


class TestCatalogueInstall(unittest.TestCase):
	"""Bench integration: end-to-end install of two signed fixture packages."""

	@classmethod
	def setUpClass(cls):
		cls.priv, cls.pub = signing.generate_keypair()

	def setUp(self):
		frappe.set_user("Administrator")
		self._conf = dict(frappe.conf)
		frappe.conf[lc.FLAG] = 1
		from huf.ai.openapi_import.api import FLAG as OPENAPI_FLAG

		frappe.conf[OPENAPI_FLAG] = 1
		frappe.conf[cat.CONF_PUBLISHERS] = {PUB: self.pub}
		frappe.conf[cat.CONF_MODE] = "warn_unsigned"
		self.installed = []

	def tearDown(self):
		frappe.set_user("Administrator")
		for pid in self.installed:
			if frappe.db.exists(lc.PLUGIN, pid):
				ip.uninstall_package(pid)
		frappe.conf.clear()
		frappe.conf.update(self._conf)
		frappe.db.rollback()

	def run_install(self, body, m, idx=None, **entry_kw):
		e = entry_for(body, m, **entry_kw)
		idx = cat.parse_index(idx or index_of(e))
		with mock.patch.object(cat, "_get", return_value=body):
			return cat.install_entry(idx["plugins"][0], idx)

	def test_two_signed_packages_install_declaratively(self):
		for pid, svc in (("com.acme.catone", "minitracker"), ("com.acme.cattwo", "othertracker")):
			def mut(d, m, svc=svc):
				p = os.path.join(d, "integration.json")
				desc = json.load(open(p))
				desc["service"] = svc
				json.dump(desc, open(p, "w"))
			body, m = build_zip(pid, sign_with=self.priv, mutate=mut)
			res = self.run_install(body, m)
			self.installed.append(pid)
			self.assertEqual(res["signature"], "valid")
			self.assertTrue(res["tools"])
			doc = frappe.get_doc(lc.PLUGIN, pid)
			self.assertEqual(doc.source, "catalogue")
			self.assertEqual(doc.trust_level, "Declarative")
			self.assertEqual(doc.status, "Pending Approval")  # network_origins need approval
			tool = frappe.get_doc("Agent Tool Function", res["tools"][0]["tool"])
			self.assertFalse(tool.allowed_for_guest)

	def test_catalogue_source_refused_without_verification(self):
		with self.assertRaises(frappe.PermissionError):
			ip.install_package(FIXTURE, source="catalogue")

	def test_hash_mismatch(self):
		body, m = build_zip(sign_with=self.priv)
		with self.assertRaises(cat.CatalogueError):
			self.run_install(body, m, sha256="0" * 64)

	def test_tampered_archive_rejected(self):
		body, m = build_zip(sign_with=self.priv)
		def tamper(d, mm):
			open(os.path.join(d, "spec.json"), "a").write(" ")
		signed_body, sm = build_zip(sign_with=self.priv)
		# sign then change a file afterwards
		zin = zipfile.ZipFile(io.BytesIO(signed_body))
		out = io.BytesIO()
		with zipfile.ZipFile(out, "w") as zo:
			for n in zin.namelist():
				data = zin.read(n)
				zo.writestr(n, data + b" " if n == "spec.json" else data)
		with self.assertRaises(cat.CatalogueError):
			self.run_install(out.getvalue(), sm)

	def test_unsigned_needs_approval_and_require_signed_rejects(self):
		body, m = build_zip(unsigned=True)
		with self.assertRaises(cat.CatalogueError):
			self.run_install(body, m)  # warn mode, not approved
		frappe.conf[cat.CONF_MODE] = "require_signed"
		with self.assertRaises(cat.CatalogueError):
			cat.install_entry(cat.parse_index(index_of(entry_for(body, m)))["plugins"][0], {}, approve_unsigned=True)

	def test_unsigned_installs_when_approved(self):
		body, m = build_zip("com.acme.unsigned", unsigned=True)
		idx = cat.parse_index(index_of(entry_for(body, m)))
		with mock.patch.object(cat, "_get", return_value=body):
			res = cat.install_entry(idx["plugins"][0], idx, approve_unsigned=True)
		self.installed.append("com.acme.unsigned")
		self.assertEqual(res["signature"], "unsigned")

	def test_unknown_or_revoked_publisher_rejected(self):
		body, m = build_zip(sign_with=self.priv)
		frappe.conf[cat.CONF_PUBLISHERS] = {}
		with self.assertRaises(cat.CatalogueError):
			self.run_install(body, m)
		frappe.conf[cat.CONF_PUBLISHERS] = {PUB: self.pub}
		with self.assertRaises(cat.CatalogueError):
			self.run_install(body, m, idx=index_of(entry_for(body, m), revoked={"publishers": [PUB]}))

	def test_function_path_rejected(self):
		def mut(d, m):
			desc = json.load(open(os.path.join(d, "integration.json")))
			desc["function_path"] = "os.system"
			json.dump(desc, open(os.path.join(d, "integration.json"), "w"))
		body, m = build_zip(sign_with=self.priv, mutate=mut)
		with self.assertRaises(cat.CatalogueError):
			self.run_install(body, m)

	def test_out_of_origin_base_url_rejected(self):
		body, m = build_zip(sign_with=self.priv, origins=["https://other.example.com"])
		with self.assertRaises(cat.CatalogueError):
			self.run_install(body, m)

	def test_manifest_entry_mismatch_and_type(self):
		body, m = build_zip(sign_with=self.priv)
		with self.assertRaises(cat.CatalogueError):
			self.run_install(body, m, version="9.9.9")
		with self.assertRaises(cat.CatalogueError):
			self.run_install(body, m, type="skill")

	def test_incompatible_and_disabled(self):
		body, m = build_zip(sign_with=self.priv)
		with self.assertRaises(cat.CatalogueError):
			self.run_install(body, m, huf_compat=">=999.0.0")
		frappe.conf[lc.FLAG] = 0
		with self.assertRaises(cat.CatalogueError):
			self.run_install(body, m)

	def test_upload_source_still_refused(self):
		with self.assertRaises(frappe.PermissionError):
			ip.install_package(FIXTURE, source="upload")

	def test_endpoints_require_system_manager(self):
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			cat.get_catalogue(URL)
		with self.assertRaises(frappe.PermissionError):
			cat.install_from_catalogue("a.b", URL)

	def test_get_catalogue_annotates(self):
		body, m = build_zip(sign_with=self.priv)
		idx = cat.parse_index(index_of(entry_for(body, m, huf_compat=">=999.0.0")))
		idx["url"] = URL
		with mock.patch.object(cat, "fetch_index", return_value=idx):
			out = cat.get_catalogue(URL)
		self.assertFalse(out["plugins"][0]["compatible"])
		self.assertTrue(out["configured"])
