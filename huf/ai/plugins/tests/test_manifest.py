import json
import os
import tempfile
import unittest

from huf.ai.plugins import cli, manifest as mf

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
CAPS = {"agent.use", "agent.create"}


def good(**kw):
	m = {"manifest_version": 1, "id": "com.acme.crm", "type": "integration_package",
		"name": "CRM", "version": "1.2.3", "huf_compat": ">=1.0.0-beta.1 <2.0.0"}
	m.update(kw)
	return m


def codes(issues, level=None):
	return {i["code"] for i in issues if level is None or i["level"] == level}


class TestSemver(unittest.TestCase):
	def test_ranges(self):
		self.assertTrue(mf.satisfies("1.5.0", ">=1.0.0 <2.0.0"))
		self.assertFalse(mf.satisfies("2.0.0", ">=1.0.0 <2.0.0"))
		self.assertFalse(mf.satisfies("1.0.0-beta.10", ">=1.0.0"))
		self.assertTrue(mf.satisfies("1.0.0-beta.10", ">=1.0.0-beta.2"))
		self.assertTrue(mf.satisfies("1.0.0-beta.10", ">=1.0.0-beta.9"))
		self.assertTrue(mf.satisfies("1.0.0", "==1.0.0"))
		self.assertIsNone(mf.satisfies("x", ">=1.0.0"))
		self.assertIsNone(mf.satisfies("1.0.0", "garbage"))
		self.assertIsNone(mf.parse_range(""))


class TestValidate(unittest.TestCase):
	def v(self, m, **kw):
		return mf.validate(m, capabilities=CAPS, **kw)

	def test_valid_all_types(self):
		for t in mf.PLUGIN_TYPES:
			self.assertEqual(self.v(good(type=t)), [], t)

	def test_not_object(self):
		self.assertIn("bad_type", codes(self.v([])))

	def test_missing_required(self):
		self.assertEqual(
			{i["path"] for i in self.v({"manifest_version": 1}) if i["code"] == "missing"},
			{"id", "type", "name", "version"})

	def test_bad_fields(self):
		for key, val, code in [("id", "Bad_ID", "bad_id"), ("id", "single", "bad_id"),
			("type", "plugin", "bad_type_value"), ("version", "1.0", "bad_version"),
			("manifest_version", 2, "manifest_version"), ("huf_compat", "~1", "bad_range"),
			("name", " ", "bad_name"), ("author", 3, "bad_type")]:
			self.assertIn(code, codes(self.v(good(**{key: val}))), key)

	def test_unknown_key_warns(self):
		i = self.v(good(extra=1, provides={"widgets": []}))
		self.assertEqual(codes(i, "warning"), {"unknown_key"})
		self.assertEqual(codes(i, "error"), set())

	def test_id_collision(self):
		self.assertIn("id_collision", codes(self.v(good(), known_ids={"com.acme.crm"})))

	def test_compat_enforced(self):
		self.assertIn("incompatible", codes(self.v(good(), running_huf_version="2.1.0")))
		self.assertEqual(self.v(good(), running_huf_version="1.0.0"), [])
		self.assertIn("incompatible", codes(self.v(good(frappe_compat=">=16.0.0"), running_frappe_version="15.0.0")))

	def test_depends_on(self):
		i = self.v(good(depends_on={"plugins": {"com.acme.crm": ">=1.0.0", "bad": ">=1", "com.x.y": "zz"}}))
		self.assertTrue({"self_dependency", "bad_id", "bad_range"} <= codes(i))
		self.assertIn("bad_type", codes(self.v(good(depends_on={"frappe_apps": "erpnext"}))))

	def test_capabilities(self):
		i = self.v(good(capabilities_required={"capabilities": ["agent.use", "nope.x"]}))
		self.assertEqual(
			[x["message"] for x in i if x["code"] == "unknown_capability"], ["unknown capability 'nope.x'"])
		self.assertIn("bad_type", codes(self.v(good(capabilities_required={"secrets": [1]}))))

	def test_integration_package_is_declarative(self):
		self.assertIn("python_not_allowed", codes(self.v(good(provides={"apps": ["x"]}))))
		self.assertIn("function_path_not_allowed",
			codes(self.v(good(hooks={"on_install": ["my.mod.fn"]}))))
		self.assertEqual(self.v(good(type="frappe_app", hooks={"on_install": ["my.mod.fn"]})), [])
		self.assertEqual(self.v(good(hooks={"on_install": ["seed-tools"]})), [])


class TestSynthesisAndCli(unittest.TestCase):
	def test_schema_file_is_valid_json_and_in_sync(self):
		with open(os.path.join(ROOT, "plugins", "manifest.schema.json")) as f:
			schema = json.load(f)
		self.assertEqual(set(schema["properties"]), mf.KNOWN_KEYS)
		self.assertEqual(schema["properties"]["type"]["enum"], list(mf.PLUGIN_TYPES))

	def test_synthesise_knowledge_skill(self):
		p = os.path.join(ROOT, "skills", "builtin", "huf_knowledge_skill")
		res = cli.validate(p)
		self.assertTrue(res["ok"], res["issues"])
		self.assertTrue(res["synthesised"])
		self.assertEqual(res["manifest"]["type"], "skill")
		self.assertEqual(res["manifest"]["id"], "local.huf-knowledge-skill")
		self.assertIn("synthesised", codes(res["issues"], "warning"))
		self.assertFalse(cli.validate(p, strict=True)["ok"])

	def test_synthesise_fixture_app(self):
		res = cli.validate(os.path.join(ROOT, "app_seeding", "tests", "fixture_app"))
		self.assertTrue(res["ok"], res["issues"])
		self.assertEqual(res["manifest"]["type"], "frappe_app")
		self.assertEqual(res["manifest"]["provides"]["tools"], ["crm_lookup", "crm_open", "crm_send"])

	def test_file_and_dir_load(self):
		with tempfile.TemporaryDirectory() as d:
			with open(os.path.join(d, "huf-plugin.json"), "w") as f:
				json.dump(good(), f)
			for p in (d, os.path.join(d, "huf-plugin.json")):
				res = cli.validate(p)
				self.assertTrue(res["ok"] and not res["synthesised"], res)

	def test_bad_inputs(self):
		with tempfile.TemporaryDirectory() as d:
			bad = os.path.join(d, "huf-plugin.json")
			with open(bad, "w") as f:
				f.write("{nope")
			self.assertIn("load_failed", codes(cli.validate(bad)["issues"]))
			with open(bad, "w") as f:
				f.write("[]")
			self.assertFalse(cli.validate(bad)["ok"])
			self.assertIn("load_failed", codes(cli.validate(os.path.join(d, "empty"))["issues"]))
			self.assertEqual(cli.main([]), 2)
			self.assertEqual(cli.main([bad]), 1)


if __name__ == "__main__":
	unittest.main()


class TestHardening(unittest.TestCase):
	def test_non_ascii_digits_rejected(self):
		self.assertIsNone(mf.parse_semver("\u0661.\u0660.\u0660"))

	def test_non_string_dependency_key_does_not_crash(self):
		m = good(depends_on={"plugins": {5: "1.0.0"}})
		self.assertIn("bad_id", codes(mf.validate(m, capabilities=CAPS)))
