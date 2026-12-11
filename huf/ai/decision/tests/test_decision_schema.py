"""Schema-level checks for the PR1 decision runtime activation data model."""
from __future__ import annotations

import json
from pathlib import Path
import unittest


ROOT = Path(__file__).parents[3] / "huf" / "doctype"


class TestDecisionSchema(unittest.TestCase):
    def load(self, slug):
        return json.loads((ROOT / slug / f"{slug}.json").read_text())

    def test_canonical_and_serving_identity_are_separate(self):
        model = self.load("decision_model")
        deployment = self.load("decision_deployment")
        model_fields = {field["fieldname"] for field in model["fields"]}
        deployment_fields = {field["fieldname"] for field in deployment["fields"]}
        self.assertIn("canonical_version", model_fields)
        self.assertIn("decision_model", deployment_fields)
        self.assertIn("ai_model", deployment_fields)
        self.assertIn("provider", deployment_fields)
        self.assertIn("provider_model_id", deployment_fields)
        self.assertNotIn("provider_model_id", model_fields)

    def test_model_family_has_adapter_id(self):
        family = self.load("decision_model_family")
        fields = {field["fieldname"]: field for field in family["fields"]}
        self.assertIn("adapter_id", fields)
        self.assertEqual(fields["adapter_id"]["fieldtype"], "Data")

    def test_deployment_capabilities_and_wire_protocol(self):
        deployment = self.load("decision_deployment")
        fields = {field["fieldname"] for field in deployment["fields"]}
        self.assertTrue({"supports_select", "supports_judge", "supports_score"} <= fields)
        self.assertIn("input_modalities", fields)
        self.assertIn("ai_model", fields)
        self.assertIn("wire_protocol", fields)
        self.assertIn("endpoint_path", fields)

    def test_call_has_resolved_provider_and_origin_metadata(self):
        call = self.load("decision_call")
        call_fields = {field["fieldname"] for field in call["fields"]}
        # resolved_provider replaces decision_provider
        self.assertIn("resolved_provider", call_fields)
        self.assertNotIn("decision_provider", call_fields)
        # origin metadata fields
        self.assertIn("origin_type", call_fields)
        self.assertIn("automation", call_fields)
        self.assertIn("shadow_of", call_fields)
        self.assertIn("decision_model", call_fields)
        self.assertIn("resolved_model_version", call_fields)
        self.assertIn("deployment_fallback_chain", call_fields)
        self.assertIn("fallback_action", call_fields)
        self.assertIn("state_hash", call_fields)

    def test_policy_has_api_access_control(self):
        policy = self.load("decision_policy")
        policy_fields = {field["fieldname"] for field in policy["fields"]}
        self.assertIn("allow_api_access", policy_fields)
        self.assertIn("definition_json", policy_fields)
        self.assertIn("fingerprint", policy_fields)
        self.assertIn("current_version", policy_fields)

    def test_agent_has_decision_bindings(self):
        agent = self.load("agent")
        fields = {field["fieldname"] for field in agent["fields"]}
        self.assertIn("decision_bindings", fields)


if __name__ == "__main__":
    unittest.main()


class TestGapClosureSchema(unittest.TestCase):
    def load(self, slug):
        return json.loads((ROOT / slug / f"{slug}.json").read_text())

    def test_decision_call_eval_origin_and_link(self):
        fields = {f["fieldname"]: f for f in self.load("decision_call")["fields"]}
        self.assertIn("Eval", fields["origin_type"]["options"].split("\n"))
        self.assertEqual(fields["eval_run"]["fieldtype"], "Link")
        self.assertEqual(fields["eval_run"]["options"], "Decision Eval Run")

    def test_agent_settings_decision_api_fields(self):
        settings = self.load("agent_settings")
        fields = {f["fieldname"]: f for f in settings["fields"]}
        self.assertEqual(fields["decision_compat_api_enabled"]["fieldtype"], "Check")
        self.assertEqual(fields["decision_compat_api_enabled"]["default"], "0")
        self.assertEqual(fields["decision_api_rate_limit_per_min"]["fieldtype"], "Int")
        self.assertEqual(fields["decision_api_rate_limit_per_min"]["default"], "60")
        self.assertIn("decision_compat_api_enabled", settings["field_order"])
        self.assertIn("decision_api_rate_limit_per_min", settings["field_order"])

    def test_hooks_import_declares_catalog(self):
        hooks = (Path(__file__).parents[3] / "hooks.py").read_text()
        self.assertIn("from huf.hooks_decision import *", hooks)
        decision_hooks = (Path(__file__).parents[3] / "hooks_decision.py").read_text()
        self.assertIn("huf_decision_catalog =", decision_hooks)
