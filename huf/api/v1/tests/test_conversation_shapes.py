"""Conversation responses must survive the router's plain json.dumps."""

import json
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.endpoints import conversations

CREATED = datetime(2026, 1, 2, 3, 4, 5)


def test_conversation_dates_are_json_strings():
	doc = SimpleNamespace(name="C1", agent="A", title="T", created_at=CREATED, status="Active")
	assert json.loads(json.dumps(conversations._to_public_shape(doc)))["created_at"] == "2026-01-02 03:04:05"
	doc.created_at = None
	assert conversations._to_public_shape(doc)["created_at"] is None


def test_message_dates_are_json_strings():
	history = [{"conversation_index": 1, "role": "user", "content": "hi", "creation": CREATED}]
	context = RequestContext(user="a@example.com", auth_mode=AuthMode.SESSION)
	with (
		mock.patch.object(conversations, "_get_owned_conversation"),
		mock.patch.object(conversations, "get_history", return_value=history),
	):
		answer = conversations.handle_list_messages(context, "C1")
	assert json.loads(json.dumps(answer))["messages"][0]["created_at"] == "2026-01-02 03:04:05"
