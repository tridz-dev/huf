# ruff: noqa: S101

import pytest

from huf.ai.deskai.contracts import (
	ContractError,
	require_current_revision,
	validate_action,
	validate_artifact,
	validate_context,
	validate_settings,
	validate_voice_event,
)


def test_valid_settings_and_unknown_fields_rejected():
	payload = {
		"version": 1,
		"enabled": False,
		"default_agent": None,
		"allowed_actions": ["open_record"],
		"launcher_position": "bottom-right",
		"launcher_style": "compact",
		"voice_enabled": False,
	}
	assert validate_settings(payload) == payload
	with pytest.raises(ContractError, match="unrecognized fields"):
		validate_settings({**payload, "api_key": "secret"})


def test_version_and_type_strictness():
	with pytest.raises(ContractError, match="version"):
		validate_settings(
			{
				"version": 2,
				"enabled": True,
				"default_agent": None,
				"allowed_actions": [],
				"launcher_position": "bottom-right",
				"launcher_style": "compact",
				"voice_enabled": False,
			}
		)
	with pytest.raises(ContractError, match="non-negative integer"):
		validate_voice_event({"version": 1, "session_id": "s1", "sequence": True, "state": "listening"})


def test_context_requires_record_revision_and_rejects_authority_fields():
	base = {
		"version": 1,
		"context_id": "ctx",
		"site": "site.test",
		"user": "u@example.test",
		"route": "/app/sales-order/SO-1",
		"doctype": "Sales Order",
		"docname": "SO-1",
		"modified": None,
	}
	with pytest.raises(ContractError, match="modified"):
		validate_context(base)
	valid = {**base, "modified": "2026-01-01 00:00:00"}
	assert validate_context(valid)["docname"] == "SO-1"
	with pytest.raises(ContractError, match="unrecognized fields"):
		validate_context({**valid, "is_admin": True})


def test_action_has_revision_and_typed_target_but_no_execution_authority():
	payload = {
		"version": 1,
		"kind": "update_fields",
		"target": {"doctype": "Task", "docname": "TASK-1"},
		"args": {"status": "Open"},
		"context_id": "ctx",
		"expected_revision": "rev-1",
		"idempotency_key": "once-1",
	}
	assert validate_action(payload) == payload
	with pytest.raises(ContractError, match="missing fields"):
		validate_action({key: value for key, value in payload.items() if key != "expected_revision"})
	with pytest.raises(ContractError, match="unrecognized fields"):
		validate_action({**payload, "execute": True})


def test_artifact_kinds_and_revision_binding():
	payload = {
		"version": 1,
		"kind": "record",
		"artifact_id": "a1",
		"conversation_id": "c1",
		"target_revision": "r1",
		"fields": {"title": "Example"},
	}
	assert validate_artifact(payload) == payload
	with pytest.raises(ContractError, match="unsupported"):
		validate_artifact({**payload, "kind": "html"})
	with pytest.raises(ContractError, match="unrecognized fields"):
		validate_artifact({**payload, "html": "<script/>"})


def test_voice_sequence_state_and_stale_revision():
	assert (
		validate_voice_event({"version": 1, "session_id": "v1", "sequence": 3, "state": "interrupted"})[
			"sequence"
		]
		== 3
	)
	with pytest.raises(ContractError, match="unsupported"):
		validate_voice_event({"version": 1, "session_id": "v1", "sequence": 4, "state": "running"})
	with pytest.raises(ContractError, match="stale revision"):
		require_current_revision("r1", "r2")


def test_user_message_strips_field_names_and_module_paths():
	from huf.ai.deskai.contracts import user_message

	assert user_message(ContractError("settings.enabled must be a boolean")) == "enabled must be a boolean"
	assert user_message(ContractError("ref_doctype does not match the existing report")) == (
		"source DocType does not match the existing report"
	)
	assert user_message(ContractError("Web page request has unrecognized fields: api_key, extra")) == (
		"Web page request has unrecognized fields"
	)
	assert "contract" not in user_message(ContractError("unsupported contract version"))
	assert user_message(ContractError("Standard Reports cannot be edited")) == "Standard Reports cannot be edited"
