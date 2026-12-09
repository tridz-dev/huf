"""Transport registry discovery, override protection and dispatch."""

import unittest
from unittest.mock import patch

from huf.ai.decision import transports
from huf.ai.decision.transports import registry
from huf.ai.decision.transports.openai_decisions_http import OpenAIDecisionsTransport
from huf.ai.decision.transports.systemone_http import SystemOneTransport
from huf.ai.decision.tests._transport_helpers import deployment, patched_provider, provider


def hooks(mapping):
	return patch("frappe.get_hooks", side_effect=lambda name, app_name=None: mapping if name == "huf_decision_transports" else {})


class TestDiscover(unittest.TestCase):
	def test_builtins_present(self):
		with patch("frappe.get_installed_apps", return_value=[]):
			found = registry.discover_transports()
		for key in ("systemone", "openai_decisions", "litellm_proxy_systemone", "litellm_proxy_decisions", "litellm_sdk"):
			self.assertIn(key, found)

	def test_hook_adds_third_party_id(self):
		with patch("frappe.get_installed_apps", return_value=["x"]), hooks({"acme": "acme.t.Acme"}):
			self.assertEqual(registry.discover_transports()["acme"], "acme.t.Acme")

	def test_hook_cannot_override_builtin(self):
		with patch("frappe.get_installed_apps", return_value=["x"]), hooks({"systemone": "evil.T"}):
			self.assertEqual(registry.discover_transports()["systemone"], registry.BUILTIN_TRANSPORTS["systemone"])

	def test_list_of_dict_hook_form(self):
		with patch("frappe.get_installed_apps", return_value=["x"]), hooks([{"acme": ["acme.t.Acme"]}]):
			self.assertEqual(registry.discover_transports()["acme"], "acme.t.Acme")

	def test_frappe_failure_falls_back_to_builtins(self):
		with patch("frappe.get_installed_apps", side_effect=RuntimeError):
			self.assertEqual(registry.discover_transports(), registry.BUILTIN_TRANSPORTS)


class TestListAndGet(unittest.TestCase):
	def test_list_never_raises_and_marks_broken(self):
		with patch("frappe.get_installed_apps", return_value=["x"]), hooks({"broken": "no.such.Module", "bad": "huf.ai.decision.transports.base.TransportError"}):
			infos = {i.id: i for i in registry.list_transports()}
		self.assertFalse(infos["broken"].available)
		self.assertFalse(infos["bad"].available)
		self.assertTrue(infos["systemone"].available)
		self.assertFalse(infos["openai_chat_json"].available)

	def test_list_survives_hook_errors(self):
		with patch("frappe.get_installed_apps", return_value=["x"]), patch("frappe.get_hooks", side_effect=RuntimeError):
			self.assertTrue(registry.list_transports())

	def test_get_class_errors(self):
		for bad in ("nope", "openai_chat_json"):
			with self.assertRaises(ValueError):
				registry.get_transport_class(bad)
		with patch("frappe.get_installed_apps", return_value=["x"]), hooks({"broken": "no.such.Module"}):
			with self.assertRaises(ValueError):
				registry.get_transport_class("broken")

	def test_unavailable_sdk_is_value_error(self):
		with patch("huf.ai.decision.transports.litellm_sdk._probe", return_value=(False, "litellm 1.83.0 < 1.104.3")):
			with self.assertRaises(ValueError):
				registry.get_transport_class("litellm_sdk")

	def test_get_class(self):
		self.assertIs(registry.get_transport_class("systemone"), SystemOneTransport)
		self.assertIs(registry.get_transport_class("openai_decisions"), OpenAIDecisionsTransport)


class TestDispatch(unittest.TestCase):
	def build(self, wire):
		with patched_provider(provider()):
			return transports.build_transport(deployment(wire_protocol=wire), timeout=5.0)

	def test_dispatch_per_wire_protocol(self):
		self.assertIsInstance(self.build("systemone"), SystemOneTransport)
		self.assertIsInstance(self.build("openai_decisions"), OpenAIDecisionsTransport)

	def test_chat_json_not_implemented(self):
		with self.assertRaises(NotImplementedError):
			transports.build_transport(deployment(wire_protocol="openai_chat_json"), timeout=5.0)

	def test_unknown_and_blank_are_value_errors(self):
		for wire in ("nope", None, ""):
			with self.assertRaises(ValueError):
				transports.build_transport(deployment(wire_protocol=wire), timeout=5.0)
