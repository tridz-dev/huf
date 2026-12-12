"""V2-05: regenerate re-runs the last user message without inserting a new user Agent Message.

Mock tests (no site needed).
Run: bench --site <site> run-tests --app huf --module huf.ai.agent.tests.test_regenerate
"""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.agent import chat
from huf.ai.agent.chat_guards import regenerate as rg
from huf.ai.agent.tests.test_stream_create_tools_enabled import _render_and_capture


def _msg(name, role, content="x", kind="Message", status="Completed", superseded=False):
	return {
		"name": name,
		"role": role,
		"kind": kind,
		"content": content,
		"status": status,
		"context_policy": "exclude" if superseded else None,
		"visibility": "audit_only" if superseded else None,
	}


def _env(rows, owner="u@x.com", active_run=False, user="u@x.com"):
	db = MagicMock()
	db.get_value.return_value = owner
	db.exists.return_value = active_run
	return db, [
		patch.object(rg.frappe, "db", db),
		patch.object(rg.frappe, "session", SimpleNamespace(user=user)),
		patch.object(rg.frappe, "get_all", return_value=rows),
		patch.object(rg.frappe, "throw", side_effect=lambda m, exc=frappe.ValidationError, *a, **k: (_ for _ in ()).throw(exc(m))),
		patch.object(rg, "_", side_effect=lambda m: m),
	]


class TestPrepare(unittest.TestCase):
	def _run(self, rows, **kw):
		db, ps = _env(rows, **kw)
		for p in ps:
			p.start()
			self.addCleanup(p.stop)
		return db

	def test_completed_reply_is_superseded(self):
		# newest first
		self._run([_msg("a2", "agent"), _msg("t1", "tool", kind="Tool Result"), _msg("u1", "user", "hello"), _msg("a0", "agent")])
		turn = rg.prepare_regenerate("C1")
		self.assertEqual((turn.prompt, turn.user_message, turn.superseded), ("hello", "u1", ["a2", "t1"]))

	def test_failed_reply_and_bare_user_turn(self):
		self._run([_msg("e1", "agent", kind="Error", status="Failed"), _msg("u1", "user", "hi")])
		self.assertEqual(rg.prepare_regenerate("C1").superseded, ["e1"])
		self._run([_msg("u1", "user", "hi")])
		self.assertEqual(rg.prepare_regenerate("C1").superseded, [])

	def test_already_superseded_rows_are_skipped(self):
		self._run([_msg("a3", "agent"), _msg("a2", "agent", superseded=True), _msg("u1", "user", "hi")])
		self.assertEqual(rg.prepare_regenerate("C1").superseded, ["a3"])

	def test_rejects_non_owner(self):
		self._run([_msg("u1", "user")], owner="other@x.com")
		with self.assertRaises(frappe.PermissionError):
			rg.prepare_regenerate("C1")

	def test_rejects_running(self):
		self._run([_msg("u1", "user")], active_run=True)
		with self.assertRaises(frappe.ValidationError):
			rg.prepare_regenerate("C1")
		self._run([_msg("a1", "agent", status="Started"), _msg("u1", "user")])
		with self.assertRaises(frappe.ValidationError):
			rg.prepare_regenerate("C1")

	def test_rejects_no_user_message(self):
		self._run([_msg("a1", "agent")])
		with self.assertRaises(frappe.ValidationError):
			rg.prepare_regenerate("C1")

	def test_apply_excludes_context_only_and_unlinks_user_message(self):
		db = self._run([])
		cache = MagicMock()
		with patch.object(rg.frappe, "cache", return_value=cache):
			rg.apply_regenerate(rg.RegenerateTurn("C1", "u1", "hi", ["a2", "t1"]))
		calls = [c.args[:3] for c in db.set_value.call_args_list]
		self.assertEqual(calls[0], ("Agent Message", "a2", "context_policy"))
		self.assertNotIn("visibility", str(calls))  # old reply stays visible until the new run succeeds
		self.assertEqual(calls[-1], ("Agent Message", "u1", "agent_run"))
		cache.set_value.assert_called_once()

	def _settle(self, success):
		db = self._run([])
		cache = MagicMock()
		cache.get_value.return_value = [["a2", "include_full"], ["t1", None]]
		with patch.object(rg.frappe, "cache", return_value=cache):
			rg.settle_regenerate("C1", success)
		cache.delete_value.assert_called_once()
		return db

	def test_settle_success_hides_old_reply(self):
		db = self._settle(True)
		self.assertEqual(
			db.set_value.call_args_list[0].args,
			("Agent Message", "a2", {"context_policy": "exclude", "visibility": "audit_only"}),
		)

	def test_settle_failure_restores_old_reply(self):
		db = self._settle(False)
		self.assertEqual([c.args for c in db.set_value.call_args_list],
			[("Agent Message", "a2", "context_policy", "include_full"), ("Agent Message", "t1", "context_policy", None)])

	def test_settle_without_pending_is_noop(self):
		db = self._run([])
		cache = MagicMock(get_value=MagicMock(return_value=None))
		with patch.object(rg.frappe, "cache", return_value=cache):
			rg.settle_regenerate("C1", True)
		db.set_value.assert_not_called()


class TestRestRegenerate(unittest.TestCase):
	def test_runs_stored_prompt_without_new_user_message(self):
		conv = SimpleNamespace(name="C1", is_active=1, agent="A", channel="Chat", model=None)
		run = MagicMock(return_value={"conversation_id": "C1"})
		turn = rg.RegenerateTurn("C1", "u1", "stored prompt", ["a2"])
		with patch.object(chat.frappe, "get_doc", return_value=conv), \
			patch.object(chat.frappe, "db", MagicMock(get_value=MagicMock(return_value="m"))), \
			patch.object(chat, "assert_chat_enabled_for"), \
			patch.object(chat, "_stored_conversation_model", return_value="m"), \
			patch.object(chat, "run_agent_sync", run), \
			patch.object(chat.regenerate_turns, "prepare_regenerate", return_value=turn) as prep, \
			patch.object(chat.regenerate_turns, "apply_regenerate") as apply:
			chat.send_message_to_conversation(conversation="C1", regenerate=1)
		prep.assert_called_once_with("C1")
		apply.assert_called_once_with(turn)
		kw = run.call_args.kwargs
		self.assertEqual(kw["prompt"], "stored prompt")
		self.assertTrue(kw["skip_user_message"])

	def test_plain_send_still_requires_message(self):
		with patch.object(chat.frappe, "throw", side_effect=frappe.ValidationError), patch.object(chat, "_", side_effect=lambda m: m):
			with self.assertRaises(frappe.ValidationError):
				chat.send_message_to_conversation(conversation="C1")


class TestStreamRegenerate(unittest.TestCase):
	def test_stream_uses_stored_prompt_and_skips_user_message(self):
		turn = rg.RegenerateTurn("C1", "u1", "stored prompt", ["a2"])
		with patch("huf.ai.agent.chat_guards.regenerate.prepare_regenerate", return_value=turn), \
			patch("huf.ai.agent.chat_guards.regenerate.apply_regenerate") as apply:
			kw = _render_and_capture({"conversation_id": "C1", "regenerate": "1"})
		apply.assert_called_once_with(turn)
		self.assertEqual(kw["prompt"], "stored prompt")
		self.assertTrue(kw["skip_user_message"])
		self.assertEqual(kw["conversation_id"], "C1")

	def test_stream_regenerate_needs_conversation(self):
		with patch("huf.ai.agent.chat_guards.regenerate.prepare_regenerate") as prep:
			kw = _render_and_capture({"create_new": "1", "regenerate": "1"})
		self.assertEqual(kw, {})
		prep.assert_not_called()
