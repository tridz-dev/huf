"""A refused run must reach the API caller with its reason, not as an internal error."""

from unittest import mock

import frappe
import pytest

from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.endpoints import responses
from huf.api.v1.errors import AuthorizationError, RateLimitError, ValidationError


def _create(access=None, chat=None):
	context = RequestContext(user="a@example.com", auth_mode=AuthMode.SESSION)
	with (
		mock.patch.object(responses, "require_scope"),
		mock.patch.object(responses, "require_agent_allowed"),
		mock.patch.object(responses.frappe, "db", mock.Mock()),
		mock.patch.object(responses.frappe, "get_doc"),
		mock.patch.object(responses, "assert_agent_access", side_effect=access),
		mock.patch.object(responses, "run_agent_sync_chat", side_effect=chat),
	):
		return responses.handle_create_response(context, "A", "hi")


def test_agent_without_access_is_a_403_with_the_reason():
	with pytest.raises(AuthorizationError, match="You do not have access to run this agent"):
		_create(access=frappe.PermissionError("You do not have access to run this agent."))


def test_agent_without_chat_is_a_400_with_the_reason():
	with pytest.raises(ValidationError, match="does not allow chat"):
		_create(chat=frappe.ValidationError("Agent 'A' does not allow chat/streaming."))


def test_rate_limited_run_is_a_429():
	with pytest.raises(RateLimitError):
		_create(chat=frappe.RateLimitExceededError("slow down"))
