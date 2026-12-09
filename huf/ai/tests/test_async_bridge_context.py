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
		from huf.ai.agent.draft_context import _DRAFT_AGENT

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
