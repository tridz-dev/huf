"""DeskAI chat history endpoints: own conversations only, titles, ordering, context label."""

# ruff: noqa: S101

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import Mock

import frappe
import pytest

if isinstance(frappe.whitelist, Mock):
	frappe.whitelist = lambda **kwargs: lambda function: function

from huf.ai.deskai.history import api

ME = "me@example.test"


def row(**kw):
	return SimpleNamespace(**kw)


def fake(conversations=None, messages=None, calls=None, owner=ME, channel="deskai", user=ME, perm=True):
	def get_all(doctype, filters=None, **kw):
		if doctype == "Agent Conversation":
			assert filters["owner"] == user and filters["channel"] == "deskai"
			return conversations or []
		if doctype == "Agent Message":
			rows = [m for m in (messages or []) if m.conversation == filters["conversation"]]
			if filters.get("role") == "user":
				rows = [m for m in rows if m.role == "user"]
			return rows[: kw.get("limit_page_length") or None]
		return calls or []

	return SimpleNamespace(
		session=SimpleNamespace(user=user),
		has_permission=lambda *a, **k: perm,
		get_all=get_all,
		db=SimpleNamespace(
			get_value=lambda doctype, name, field=None, **kw: (
				row(owner=owner, channel=channel) if isinstance(field, list) else None
			)
		),
		AuthenticationError=frappe.AuthenticationError,
		PermissionError=frappe.PermissionError,
		throw=lambda msg, exc=Exception: (_ for _ in ()).throw(exc(msg)),
		log_error=lambda **kw: None,
		_=lambda s: s,
	)


@pytest.fixture
def use(monkeypatch):
	def apply(**kw):
		f = fake(**kw)
		monkeypatch.setattr(api, "frappe", f)
		monkeypatch.setattr("huf.ai.api_support.frappe", f)
		monkeypatch.setattr("huf.ai.api_support._", lambda s: s)
		return f

	return apply


def msg(conv, role, content, creation):
	return row(conversation=conv, name=f"{conv}-{creation}", role=role, content=content, creation=creation)


def test_list_returns_title_from_first_message_and_skips_empty(use):
	use(
		conversations=[
			row(name="A", last_activity="2026-01-02 10:00:00", creation="x", conversation_data=None),
			row(name="B", last_activity="2026-01-01 10:00:00", creation="x", conversation_data=None),
		],
		messages=[msg("A", "user", "  Summarize   this\nstudent  ", "1")],
	)
	out = api.list_history(limit=10)
	assert [i["name"] for i in out["items"]] == ["A"]
	assert out["items"][0]["title"] == "Summarize this student"


def test_title_is_truncated():
	assert len(api._title("x" * 300)) == api.TITLE_CHARS
	assert api._title("x" * 300).endswith("…")


def test_context_label_comes_from_stored_item():
	data = json.dumps({"items": [{"name": "deskai_context", "value": {"doctype": "Student", "docname": "S1", "junk": 1}}]})
	assert api._stored_context(data) == {"doctype": "Student", "docname": "S1"}
	assert api._stored_context("not json") is None
	assert api._stored_context(None) is None


def test_list_requires_login(use):
	use(user="Guest")
	with pytest.raises(frappe.AuthenticationError):
		api.list_history()


def test_get_history_refuses_someone_elses_conversation(use):
	use(owner="other@example.test")
	with pytest.raises(frappe.PermissionError):
		api.get_history("C1")


def test_get_history_refuses_other_channel_and_blank_id(use):
	use(channel="api")
	with pytest.raises(frappe.PermissionError):
		api.get_history("C1")
	use()
	with pytest.raises(frappe.PermissionError):
		api.get_history("")


def test_get_history_merges_messages_and_tool_results_in_order(use):
	use(
		messages=[msg("C1", "user", "hi", "2026-01-01 10:00:00"), msg("C1", "agent", "done", "2026-01-01 10:00:09")],
		calls=[
			row(name="T1", tool="deskai_get_context", tool_result='{"status": "ok"}', status="Success", creation="2026-01-01 10:00:05"),
			row(name="T2", tool="x", tool_result="not json", status="Success", creation="2026-01-01 10:00:06"),
		],
	)
	# the fake only filters messages by conversation and role through filters["conversation"]
	out = api.get_history("C1")
	assert [(i["type"], i.get("role") or i.get("tool")) for i in out["items"]] == [
		("message", "user"),
		("tool", "deskai_get_context"),
		("message", "agent"),
	]
