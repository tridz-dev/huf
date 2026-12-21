# ruff: noqa: S101
import json
import sys
import time
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from huf.ai.deskai import pending_actions as pa
from huf.ai.tools.support import run_context_args


class FakeCache:
	def __init__(self):
		self.store = {}

	def set_value(self, key, value, expires_in_sec=None):
		self.store[key] = value

	def get_value(self, key):
		return self.store.get(key)

	def delete_value(self, key):
		self.store.pop(key, None)

	def make_key(self, key):
		return "raw:" + key

	def set(self, key, value, ex=None, nx=False):
		if nx and key in self.store:
			return None
		self.store[key] = value
		return True


HANDLER = "app.actions.publish"


def _env(user="u@x.test", owner="u@x.test", handler=None):
	cache = FakeCache()
	handler = handler or Mock(return_value={"name": "JRN-1", "doctype": "Journey"})
	stack = ExitStack()
	stack.enter_context(patch.object(pa.frappe, "session", SimpleNamespace(user=user), create=True))
	stack.enter_context(patch.object(pa.frappe, "cache", cache, create=True))
	stack.enter_context(patch.object(pa.frappe, "db", SimpleNamespace(get_value=Mock(return_value=owner), rollback=Mock()), create=True))
	stack.enter_context(patch.object(pa.frappe, "get_hooks", return_value=[HANDLER]))
	stack.enter_context(patch.object(pa.frappe, "get_attr", return_value=handler))
	stack.enter_context(patch.object(pa.frappe, "log_error"))
	stack.enter_context(patch.object(pa, "_note_in_conversation"))
	return stack, cache, handler


def _request():
	return pa.request_confirmation(conversation_id="C-1", handler=HANDLER, args={"journey": "JRN-1"},
		summary="Make JRN-1 live.", details={"Journey": "JRN-1"})


def test_request_returns_card_payload_without_handler_or_args():
	stack, _, _ = _env()
	with stack:
		out = _request()
	assert out["status"] == "confirmation_required"
	assert out["pending_action"]["id"].startswith("PA-")
	assert out["pending_action"]["details"] == [{"label": "Journey", "value": "JRN-1"}]
	assert "handler" not in out["pending_action"] and "args" not in out["pending_action"]


def test_approve_runs_stored_action_exactly_once():
	stack, _, handler = _env()
	with stack:
		action_id = _request()["pending_action"]["id"]
		first = pa.resolve(action_id, "approve", "C-1")
		second = pa.resolve(action_id, "approve", "C-1")
	assert first["status"] == "done"
	handler.assert_called_once_with(journey="JRN-1")
	assert second["status"] == "already_resolved"


def test_cancel_runs_nothing():
	stack, _, handler = _env()
	with stack:
		action_id = _request()["pending_action"]["id"]
		assert pa.resolve(action_id, "cancel", "C-1")["status"] == "cancelled"
	handler.assert_not_called()


def test_other_conversation_or_user_is_refused():
	stack, cache, handler = _env()
	with stack:
		action_id = _request()["pending_action"]["id"]
		with pytest.raises(pa.frappe.PermissionError):
			pa.resolve(action_id, "approve", "C-2")
		with patch.object(pa.frappe, "session", SimpleNamespace(user="other@x.test")):
			with pytest.raises(pa.frappe.PermissionError):
				pa.resolve(action_id, "approve", "C-1")
	handler.assert_not_called()


def test_expired_is_refused():
	stack, cache, handler = _env()
	with stack:
		action_id = _request()["pending_action"]["id"]
		key = pa._KEY.format(action_id)
		record = json.loads(cache.store[key])
		record["expires_at"] = int(time.time()) - 1
		cache.store[key] = json.dumps(record)
		with pytest.raises(pa.frappe.ValidationError):
			pa.resolve(action_id, "approve", "C-1")
	handler.assert_not_called()


def test_unregistered_handler_and_foreign_conversation_cannot_be_requested():
	stack, _, _ = _env(owner="someone@x.test")
	with stack:
		with pytest.raises(pa.frappe.ValidationError):
			pa.request_confirmation(conversation_id="C-1", handler="os.system", args={}, summary="x")
		with pytest.raises(pa.frappe.PermissionError):
			_request()


def test_failed_handler_reports_failure():
	stack, _, _ = _env(handler=Mock(side_effect=RuntimeError("nope")))
	with stack:
		action_id = _request()["pending_action"]["id"]
		out = pa.resolve(action_id, "approve", "C-1")
	assert out == {"status": "failed", "message": "nope"}


def test_pinned_tool_prefix_hook():
	with patch("frappe.get_hooks", return_value=["myapp.tools."]):
		assert run_context_args.is_pinned_tool_path("myapp.tools.make_live")
		assert run_context_args.is_pinned_tool_path("huf.ai.deskai.tools.read_tools.x")
		assert not run_context_args.is_pinned_tool_path("other.tools.x")


def test_handler_refusal_reports_failed_not_done():
	stack, _, _ = _env(handler=Mock(return_value={"ok": False, "message": "This caller may not use this action."}))
	with stack:
		action_id = _request()["pending_action"]["id"]
		out = pa.resolve(action_id, "approve", "C-1")
	assert out["status"] == "failed"
	assert out["message"] == "This caller may not use this action."


def _record():
	return {"id": "PA-1", "conversation_id": "C-1", "summary": "Make JRN-1 live."}


def test_outcome_is_appended_to_the_conversation_history_as_a_system_message():
	inserted = []
	doc = Mock()
	doc.insert = Mock(side_effect=lambda **k: inserted.append(k))
	with patch.object(pa.frappe, "db", SimpleNamespace(exists=Mock(return_value=True)), create=True), \
		patch.object(pa.frappe, "get_doc", return_value=doc) as get_doc, \
		patch.dict(sys.modules, {"huf.ai.tool_confirmation.followup": SimpleNamespace(_next_index=lambda c: 7),
			"huf.ai.conversation_data_tools": SimpleNamespace(api_set_conversation_data=Mock())}):
		pa._note_in_conversation(_record(), {"status": "failed", "message": "Not permitted."})
	row = get_doc.call_args.args[0]
	assert row["doctype"] == "Agent Message" and row["role"] == "system" and row["conversation"] == "C-1"
	assert row["conversation_index"] == 7
	assert "Make JRN-1 live." in row["content"] and "failed" in row["content"] and "Not permitted." in row["content"]
	assert "Do not retry automatically" in row["content"]
	assert inserted == [{"ignore_permissions": True}]


def test_history_note_per_outcome():
	assert "carried out" in pa.history_note(_record(), {"status": "done"})
	assert "Nothing was changed" in pa.history_note(_record(), {"status": "cancelled"})


def test_history_failure_never_breaks_the_resolve():
	with patch.object(pa.frappe, "db", SimpleNamespace(exists=Mock(side_effect=RuntimeError("db"))), create=True), \
		patch.object(pa.frappe, "log_error") as log:
		pa._note_in_conversation(_record(), {"status": "done"})
	log.assert_called()
