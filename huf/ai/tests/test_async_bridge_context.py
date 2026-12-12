"""_run_async_safely must carry every ContextVar into the worker thread when a loop is already running."""

import asyncio
import contextvars
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

_PROBE = contextvars.ContextVar("huf_probe_var", default=None)


def _fake_frappe():
	from contextlib import ExitStack

	stack = ExitStack()
	stack.enter_context(patch.object(frappe, "local", SimpleNamespace(site="test.site")))
	stack.enter_context(patch.object(frappe, "session", SimpleNamespace(user="Administrator")))
	for name in ("init", "connect", "destroy", "set_user"):
		stack.enter_context(patch.object(frappe, name))
	return stack


class TestAsyncBridgeContext(unittest.TestCase):
	def _run_nested(self):
		from huf.ai.agent.integration import _run_async_safely

		async def inner():
			return _PROBE.get()

		async def outer():
			return _run_async_safely(inner())

		token = _PROBE.set("carried")
		try:
			with _fake_frappe():
				return asyncio.run(outer())
		finally:
			_PROBE.reset(token)

	def test_contextvars_survive_nested_run(self):
		self.assertEqual(self._run_nested(), "carried")

	def test_draft_and_eval_context_survive(self):
		from huf.ai.agent.draft.context import _DRAFT_AGENT

		token = _DRAFT_AGENT.set("draft-doc")
		try:
			from huf.ai.agent.integration import _run_async_safely

			async def inner():
				return _DRAFT_AGENT.get()

			async def outer():
				return _run_async_safely(inner())

			with _fake_frappe():
				self.assertEqual(asyncio.run(outer()), "draft-doc")
		finally:
			_DRAFT_AGENT.reset(token)


class TestAsyncBridgeKeepsParentFrappeLocal(unittest.TestCase):
	"""Real frappe.local (no site, no DB): ContextVars reach the worker AND the parent's frappe.local survives."""

	def test_contextvars_carried_and_parent_local_untouched(self):
		from frappe.utils.local import _contextvar

		from huf.ai.agent.integration import _run_async_safely

		seen = {}

		def fake_set_user(user):
			frappe.local.session = frappe._dict(user="worker-" + str(user))
			seen["worker_user"] = frappe.local.session.user

		async def inner():
			return _PROBE.get()

		async def outer():
			return _run_async_safely(inner())

		def run():
			_contextvar.set(frappe._dict())
			frappe.local.site = "test.site"
			frappe.local.session = frappe._dict(user="Administrator", sid="parent-sid")
			parent_dict = _contextvar.get()
			token = _PROBE.set("carried")
			try:
				with patch.object(frappe, "init"), patch.object(frappe, "connect"), \
					patch.object(frappe, "set_user", fake_set_user):
					# destroy is the real one: it must clear only the worker's local
					with patch.object(frappe, "db", None):
						carried = asyncio.run(outer())
			finally:
				_PROBE.reset(token)
			self.assertEqual(carried, "carried")
			self.assertTrue(seen["worker_user"].startswith("worker-"))
			self.assertEqual(frappe.local.session.user, "Administrator")
			self.assertEqual(frappe.local.session.sid, "parent-sid")
			self.assertIs(_contextvar.get(), parent_dict)

		# Isolated context: the test never touches the process's real frappe.local.
		contextvars.copy_context().run(run)
