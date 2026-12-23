# ruff: noqa: S101

from unittest.mock import patch

import frappe
import pytest

from huf.ai.deskai import runtime_api
from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.tests.test_runtime_api import _authorized_runtime, _context, _settings


def _deny(*_args, **_kwargs):
	raise frappe.PermissionError("denied")


def _throw(message, exc=frappe.ValidationError, *_args, **_kwargs):
	raise exc(message)


def test_unauthorized_user_gets_bare_unavailable():
	stack, authorize_agent = _authorized_runtime()
	authorize_agent.side_effect = _deny
	with stack:
		assert runtime_api.bootstrap(_context()) == {"available": False}


def test_disabled_deskai_gets_unavailable_with_help_and_no_server_message():
	settings = _settings()
	settings.enabled = 0
	stack, _ = _authorized_runtime()
	# frappe.local is a stub in this fixture, so the real throw (which translates its message) cannot run.
	with (
		stack,
		patch.object(runtime_api.frappe, "get_single", return_value=settings),
		patch.object(runtime_api.frappe, "throw", side_effect=AssertionError("no red server message")),
		patch.object(runtime_api.frappe, "has_permission", return_value=True, create=True),
	):
		out = runtime_api.bootstrap(_context())
	assert out["available"] is False
	assert set(out) == {"available", "help"}
	assert out["help"]["link"] == "/app/huf-deskai-settings"


def test_disabled_deskai_help_is_generic_for_people_who_cannot_switch_it_on():
	"""R6-6: no settings link or setup detail for a user without write on the settings."""
	settings = _settings()
	settings.enabled = 0
	stack, _ = _authorized_runtime()
	with (
		stack,
		patch.object(runtime_api.frappe, "get_single", return_value=settings),
		patch.object(runtime_api.frappe, "has_permission", return_value=False, create=True),
	):
		out = runtime_api.bootstrap(_context())
	assert out == {"available": False, "help": {"code": "not_ready", "message": out["help"]["message"]}}
	assert "Settings" not in out["help"]["message"]


def test_authorized_user_shape_unchanged_plus_available():
	stack, _ = _authorized_runtime()
	with stack:
		result = runtime_api.bootstrap(_context())
	assert result["available"] is True
	assert set(result) == {"available", "settings", "context"}
	assert result["settings"]["default_agent"] == "agent-1"


def test_malformed_context_still_raises():
	stack, _ = _authorized_runtime()
	with stack, pytest.raises(ContractError):
		runtime_api.bootstrap({"bogus": 1})


def test_start_conversation_unauthorized_still_raises():
	payload = {"version": 1, "agent_name": "agent-1", "prompt": "Help", "context": _context()}
	stack, authorize_agent = _authorized_runtime()
	authorize_agent.side_effect = _deny
	with stack, pytest.raises(frappe.PermissionError):
		runtime_api.start_conversation(payload)
