"""Pure-Python checks for the Decision Runtime seed fixtures (no site needed)."""

import importlib.util
import json
import pathlib
import unittest

# Load the fixture module by path so these checks run without a Frappe install.
_SEEDS_INIT = pathlib.Path(__file__).resolve().parent / "__init__.py"
_spec = importlib.util.spec_from_file_location("decision_seed_fixtures", _SEEDS_INIT)
_fixtures = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fixtures)
load_seed_json = _fixtures.load_seed_json
seed_catalog_entries = _fixtures.seed_catalog_entries

REQUIRED_KEYS = {"key", "label", "vendor", "family", "adapter_id", "wire_protocol",
	"endpoint_path", "provider_model_id", "capabilities", "needs", "source"}


class SeedFixtureTests(unittest.TestCase):
	def test_catalog_presets_are_disabled_and_keyless(self):
		entries = seed_catalog_entries()
		self.assertEqual(len(entries), 6)
		for entry in entries:
			self.assertFalse(entry["enabled"], entry["key"])
			self.assertEqual(entry["source"], "seed")
			self.assertTrue(REQUIRED_KEYS.issubset(entry), entry["key"])
			self.assertIn("api_key", entry["needs"], entry["key"])
			self.assertNotIn("api_key_value", entry)

	def test_catalog_keys_are_unique(self):
		keys = [entry["key"] for entry in seed_catalog_entries()]
		self.assertEqual(len(keys), len(set(keys)))

	def test_demo_policy_fixture_shape(self):
		fixture = load_seed_json("demo_policy.json")
		self.assertEqual(fixture["definition"]["policy_id"], fixture["policy_name"])
		kinds = [q["kind"] for q in fixture["definition"]["questions"]]
		self.assertTrue(set(kinds) <= {"select", "judge", "score"})

	def test_demo_eval_cases_reference_policy_questions(self):
		policy = load_seed_json("demo_policy.json")["definition"]
		question_ids = {q["id"] for q in policy["questions"]}
		evalset = load_seed_json("demo_eval_set.json")
		self.assertEqual(evalset["policy"], policy["policy_id"])
		for case in evalset["cases"]:
			self.assertTrue(set(case["expected"]) <= question_ids)

	def test_loader_rejects_paths(self):
		with self.assertRaises(ValueError):
			load_seed_json("../demo_policy.json")


if __name__ == "__main__":
	unittest.main()


class DemoPolicyPurposeTest(unittest.TestCase):
	def test_purpose_is_a_select_option(self):
		doctype = pathlib.Path(__file__).resolve().parents[3] / "huf/doctype/decision_policy/decision_policy.json"
		meta = json.loads(doctype.read_text(encoding="utf-8"))
		options = next(f["options"] for f in meta["fields"] if f["fieldname"] == "purpose").split("\n")
		policy = json.loads((pathlib.Path(__file__).resolve().parent / "demo_policy.json").read_text(encoding="utf-8"))
		self.assertIn(policy["purpose"], options)


class SeedHygieneTest(unittest.TestCase):
	def test_loaders_never_create_deployments_or_models(self):
		source = (pathlib.Path(__file__).resolve().parent / "loader.py").read_text(encoding="utf-8")
		self.assertNotIn('new_doc("Decision Deployment")', source)
		self.assertNotIn('new_doc("Decision Model")', source)
