"""Deployment controller validators, exercised without a site (frappe.throw patched)."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from huf.huf.doctype.decision_deployment.decision_deployment import DecisionDeployment as DD


class Thrown(Exception):
	pass


def doc(**kw):
	values = dict(wire_protocol="systemone", transport_config_json=None, base_url_override=None, provider=None, is_new=lambda: True)
	values.update(kw)
	return SimpleNamespace(**values)


class TestValidators(unittest.TestCase):
	def setUp(self):
		patcher = patch("frappe.throw", side_effect=Thrown)
		patcher.start()
		self.addCleanup(patcher.stop)
		apps = patch("frappe.get_installed_apps", return_value=[])
		apps.start()
		self.addCleanup(apps.stop)

	def test_wire_protocol(self):
		for ok in ("systemone", "openai_decisions", "litellm_proxy_systemone"):
			DD.validate_wire_protocol(doc(wire_protocol=ok))
		with self.assertRaises(Thrown):
			DD.validate_wire_protocol(doc(wire_protocol="typo"))
		with self.assertRaises(Thrown):
			DD.validate_wire_protocol(doc(wire_protocol="openai_chat_json"))
		DD.validate_wire_protocol(doc(wire_protocol="openai_chat_json", is_new=lambda: False))

	def test_blank_defaults_to_systemone(self):
		d = doc(wire_protocol="")
		DD.validate_wire_protocol(d)
		self.assertEqual(d.wire_protocol, "systemone")

	def test_transport_options(self):
		DD.validate_transport_options(doc(transport_config_json='{"max_retries": 1}'))
		DD.validate_transport_options(doc())
		for bad in ('{"headers": {"X-Api-Key": "k"}}', "oops", '{"api_key": "k"}'):
			with self.assertRaises(Thrown):
				DD.validate_transport_options(doc(transport_config_json=bad))

	def test_base_url_override(self):
		DD.validate_base_url_override(doc())
		DD.validate_base_url_override(doc(base_url_override="https://api.example.com"))
		with self.assertRaises(Thrown):
			DD.validate_base_url_override(doc(base_url_override="ftp://api.example.com"))


class TestPatch(unittest.TestCase):
	def test_patch_is_listed_and_importable(self):
		from pathlib import Path

		import huf.patches.v1.decision_wire_protocol_data as patch_module

		self.assertTrue(callable(patch_module.execute))
		text = (Path(__file__).resolve().parents[3] / "patches.txt").read_text()
		self.assertIn("huf.patches.v1.decision_wire_protocol_data", text)
