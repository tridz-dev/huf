"""Q-67: the template status re-read stores Meta's answer from inside a ``send.message`` guard step.

The guard runs each step in a thread with ``frappe.db`` wrapped in ``guard._StepDB``. Frappe keeps per-transaction
state on ``frappe.db`` (``set_value`` records pending cache clears with ``setattr``, ``after_commit`` is a callable
object), so the re-read used to fail with ``AttributeError`` and the step stayed blocked ``template_not_approved``.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from huf.ai.channels.outbound import guard, guard_steps
from huf.ai.gateway_adapters import whatsapp_bridge as bridge
from huf.ai.whatsapp.template_access import status_refresh
from huf.ai.whatsapp.tests.test_whatsapp_template_lifecycle import LifecycleCase


class _Callbacks:
	"""Stands in for Frappe's CallbackManager: callable, with attributes Frappe reads on ``frappe.db`` itself."""

	def __init__(self):
		self._functions = []

	def __call__(self, func):
		self._functions.append(func)

	def add(self, func):
		self._functions.append(func)


class TestStepDB(unittest.TestCase):
	def test_attribute_writes_and_deletes_reach_the_connection(self):
		db = SimpleNamespace()
		wrapped = guard._StepDB(db)
		wrapped._pending_doc_cache_clears = {("WhatsApp Templates", "x")}
		self.assertEqual(db._pending_doc_cache_clears, {("WhatsApp Templates", "x")})
		self.assertEqual(wrapped._pending_doc_cache_clears, {("WhatsApp Templates", "x")})
		del wrapped._pending_doc_cache_clears
		self.assertFalse(hasattr(db, "_pending_doc_cache_clears"))

	def test_callable_helpers_are_returned_as_they_are(self):
		db = SimpleNamespace(after_commit=_Callbacks(), sql=lambda q: q)
		wrapped = guard._StepDB(db)
		self.assertIs(wrapped.after_commit, db.after_commit)
		wrapped.after_commit.add(print)
		self.assertIn(print, wrapped.after_commit._functions)
		self.assertEqual(wrapped.sql("select 1"), "select 1")  # methods still go through the lock

	def test_an_abandoned_step_can_no_longer_write_attributes(self):
		db = SimpleNamespace(x=1)
		wrapped = guard._StepDB(db)
		wrapped.abandon()
		with self.assertRaises(RuntimeError):
			wrapped.x = 2
		with self.assertRaises(RuntimeError):
			del wrapped.x
		self.assertEqual(db.x, 1)


class TestTemplateStoreInGuard(LifecycleCase):
	MODE = "bridge"

	def _created(self, name):
		self._need_bridge()
		made = self._make_template(template_name=name, body="Hi {{1}}, your receipt is ready today", sample_values="Ann",
			header_type=None, header=None, sample=None, footer=None, buttons=None)
		self.assertTrue(made["success"], made)
		key = status_refresh._cache_key(self.account.name, made["name"])
		frappe.cache().delete(key)  # the claim is a raw key (status_refresh._claim)
		self.addCleanup(frappe.cache().delete, key)
		return made["name"], made["id"]

	def _step(self, name):
		"""The template step as the guard runs it: in a step thread, on the wrapped connection. None means allowed."""
		request = {"channel": "whatsapp", "template": name, "gateway": self.bridge_gateway.name, "header": None,
			"recipient": "+15550001111", "token_names": ["name"]}
		return guard._run_step("template", guard_steps.check_template, request, 5.0)

	def _row(self, docname):
		return frappe.db.get_value("WhatsApp Templates", docname, "status")

	def test_a_pending_row_is_read_again_and_stored_inside_the_step(self):
		docname, _tid = self._created("q67_pending")
		self.server.set_template_status("q67_pending", "APPROVED")
		self.assertIsNone(self._step("q67_pending"))
		self.assertEqual(self._row(docname), "APPROVED")
		self.assertEqual(self._state(docname).status, "APPROVED")

	def test_row_pending_with_an_approved_state_heals_inside_the_step(self):
		"""The case WF-HUF-UP4 left on 4 of 7 fresh templates: the review reached the state, not the row."""
		docname, tid = self._created("q67_mirror")
		bridge.record_template_state(template_id=tid, account=self.account.name, docname=docname, event="APPROVED")
		self.server.set_template_status("q67_mirror", "APPROVED")
		self.assertEqual(self._row(docname), "PENDING")
		self.assertIsNone(self._step("q67_mirror"))
		self.assertEqual(self._row(docname), "APPROVED")

	def test_row_approved_with_a_pending_state_heals_inside_the_step(self):
		docname, _tid = self._created("q67_disagree")
		frappe.db.set_value("WhatsApp Templates", docname, "status", "APPROVED")
		self.server.set_template_status("q67_disagree", "APPROVED")
		self.assertIsNone(self._step("q67_disagree"))
		self.assertEqual(self._state(docname).status, "APPROVED")

	def test_a_failed_store_lets_the_next_send_ask_again(self):
		docname, _tid = self._created("q67_retry")
		self.server.set_template_status("q67_retry", "APPROVED")
		with patch.object(bridge, "record_template_state", return_value=None):
			self.assertEqual(self._step("q67_retry"), "template_not_approved")
		self.assertFalse(frappe.cache().get(status_refresh._cache_key(self.account.name, docname)))
		self.assertIsNone(self._step("q67_retry"))  # no minute-long wait after a failure
		self.assertEqual(self._row(docname), "APPROVED")
