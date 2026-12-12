"""Studio draft review summary tolerates row actions; unexpected tool errors are readable and logged."""

# ruff: noqa: S101

from unittest import mock

from huf.ai.deskai.tools import propose_tools, session


def test_action_fields_handles_create_and_row_actions():
	assert propose_tools._action_fields({"kind": "create_doc", "fields": ["a", "b"]}) == ["a", "b"]
	assert propose_tools._action_fields({"kind": "transition", "field": "status"}) == ["status"]
	assert propose_tools._action_fields({"kind": "transition"}) == []


def test_unexpected_exception_is_logged_and_named_not_raw():
	@session._tool(("x",))
	def deskai_boom(context, conversation_id, x=None):
		raise KeyError("fields")

	with (
		mock.patch.object(session, "_active_context", return_value={}),
		mock.patch.object(session.frappe, "log_error") as log,
	):
		result = deskai_boom(conversation_id="c1", x=1)
	assert result["status"] == "error"
	assert result["applied"] is False
	assert "deskai_boom" in result["error"]
	assert "'fields'" not in result["error"]
	log.assert_called_once()
