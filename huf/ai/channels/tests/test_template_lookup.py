# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""The channel-neutral template lookup (``huf_template_lookup``): providers are fakes, no store is read."""

from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.channels.templates import lookup


def _provider(found=None, rows=(), ambiguous=False):
	def find_template(gateway, name, language=None):
		if ambiguous:
			raise lookup.TemplateAmbiguous(name, ["en", "de", "en"])
		return found

	return SimpleNamespace(find_template=find_template, list_templates=lambda gateway, status=None, name=None: list(rows))


class TestTemplateLookup(IntegrationTestCase):
	def _with(self, *providers):
		p = patch.object(lookup, "providers", return_value=list(providers))
		p.start()
		self.addCleanup(p.stop)

	def test_first_provider_that_knows_the_template_answers_normalised(self):
		self._with(_provider(None), _provider({"provider": "x", "name": "hi", "status": "approved", "category": "utility",
			"channel": "WhatsApp", "unknown": 1, "parameters": {"body": [{"index": 1}]}}), _provider({"name": "later"}))
		found = lookup.find_template("gw", "hi")
		self.assertEqual((found["name"], found["status"], found["category"], found["channel"]), ("hi", "APPROVED", "UTILITY", "whatsapp"))
		self.assertNotIn("unknown", found)
		self.assertEqual(found["parameters"], {"body": [{"index": 1}], "header": None, "buttons": [], "carousel": False})
		self.assertEqual((found["blocked"], found["extra"], found["parameter_format"]), (False, {}, "POSITIONAL"))

	def test_nothing_known_or_no_gateway(self):
		self._with(_provider(None))
		self.assertIsNone(lookup.find_template("gw", "hi"))
		self.assertIsNone(lookup.find_template(None, "hi"))
		self.assertFalse(lookup.exists("gw", "hi"))
		self.assertEqual(lookup.list_templates(None), [])

	def test_ambiguous_name_raises_but_exists(self):
		self._with(_provider(ambiguous=True))
		with self.assertRaises(lookup.TemplateAmbiguous) as caught:
			lookup.find_template("gw", "hi")
		self.assertEqual(caught.exception.languages, ["de", "en"])
		self.assertTrue(lookup.exists("gw", "hi"))

	def test_list_joins_providers_and_drops_duplicates(self):
		row = {"provider": "a", "ref": "r1", "name": "hi", "language": "en"}
		self._with(_provider(rows=[row, dict(row)]), _provider(rows=[{**row, "provider": "b"}]))
		self.assertEqual([(r["provider"], r["ref"]) for r in lookup.list_templates("gw")], [("a", "r1"), ("b", "r1")])

	def test_provider_errors_propagate_so_a_guard_fails_closed(self):
		self._with(SimpleNamespace(find_template=lambda *a: 1 / 0))
		with self.assertRaises(ZeroDivisionError):
			lookup.find_template("gw", "hi")

	def test_hook_names_a_module_or_an_attribute(self):
		self.assertIs(lookup.resolve_plugin("huf.ai.channels.templates.lookup"), lookup)
		self.assertIs(lookup.resolve_plugin("huf.ai.channels.templates.lookup.normalise"), lookup.normalise)
		with patch.object(frappe, "get_hooks", return_value=["huf.ai.whatsapp.extension", "huf.ai.whatsapp.extension"]):
			names = [p.__name__ for p in lookup.providers()]
		self.assertEqual(names, ["huf.ai.whatsapp.extension"])

	def test_huf_registers_its_whatsapp_provider(self):
		self.assertIn("huf.ai.whatsapp.extension", frappe.get_hooks(lookup.HOOK))
