"""Focused tests for the authenticated DeskAI settings API."""

# ruff: noqa: S101

import json
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from huf.ai.deskai import settings_api
from huf.ai.deskai.contracts import ContractError


def test_read_requires_authenticated_system_manager_with_doctype_access():
	settings = _settings()
	with patch.multiple(
		settings_api.frappe,
		session=SimpleNamespace(user="manager@example.test"),
		get_roles=Mock(return_value=["System Manager"]),
		has_permission=Mock(return_value=True),
		get_single=Mock(return_value=settings),
	):
		result = settings_api._get_settings()

	assert result["settings"] == _payload()
	assert result["revision"]
	assert set(result["settings"]) == {
		"version",
		"enabled",
		"default_agent",
		"allowed_actions",
		"launcher_position",
		"launcher_style",
		"voice_enabled",
	}


@pytest.mark.parametrize(
	"user,roles,doctype_access,error",
	[
		("Guest", ["System Manager"], True, "Authentication"),
		("staff@example.test", ["Employee"], True, "System Manager"),
		("manager@example.test", ["System Manager"], False, "permission"),
	],
)
def test_read_rejects_missing_identity_or_authority(user, roles, doctype_access, error):
	throw = Mock(side_effect=RuntimeError("denied"))
	with patch.multiple(
		settings_api.frappe,
		session=SimpleNamespace(user=user),
		get_roles=Mock(return_value=roles),
		has_permission=Mock(return_value=doctype_access),
		throw=throw,
	):
		with pytest.raises(RuntimeError, match="denied"):
			settings_api._get_settings()

	throw.assert_called_once()
	assert error.lower() in throw.call_args.args[0].lower()


def test_save_validates_strict_shape_and_revision_before_mutating():
	settings = _settings()
	payload = _payload()
	with (
		patch.multiple(
			settings_api.frappe,
			session=SimpleNamespace(user="manager@example.test"),
			get_roles=Mock(return_value=["System Manager"]),
			has_permission=Mock(return_value=True),
			get_single=Mock(return_value=settings),
		),
	):
		with pytest.raises(ContractError, match="unrecognized fields"):
			settings_api._save_settings(
				{
					"version": 1,
					"expected_revision": settings_api._revision(settings),
					"settings": {**payload, "api_key": "secret"},
				}
			)
		with pytest.raises(ContractError, match="missing fields"):
			settings_api._save_settings({"version": 1, "expected_revision": "r1", "settings": {"version": 1}})

	settings.save.assert_not_called()


def test_save_serializes_write_updates_generation_and_preserves_migration_metadata():
	settings = _settings()
	settings.cutover_status = "Suppression Verified"
	settings.legacy_snapshot = '{"enabled":"0"}'
	settings.legacy_snapshot_taken = 1
	payload = {**_payload(), "enabled": True, "allowed_actions": ["record_read"]}
	frappe_db = settings_api.frappe.db
	with (
		patch.multiple(
			settings_api.frappe,
			session=SimpleNamespace(user="manager@example.test"),
			get_roles=Mock(return_value=["System Manager"]),
			has_permission=Mock(return_value=True),
			get_doc=Mock(return_value=settings),
		),
		patch.object(frappe_db, "get_value") as lock,
	):
		result = settings_api._save_settings(
			{"version": 1, "expected_revision": settings_api._revision(settings), "settings": payload}
		)

	lock.assert_called_once_with("DocType", "Huf DeskAI Settings", "name", for_update=True)
	assert settings.enabled == 1
	assert json.loads(settings.allowed_actions) == ["record_read"]
	assert settings.policy_generation == 1
	assert settings.cutover_status == "Suppression Verified"
	assert settings.legacy_snapshot == '{"enabled":"0"}'
	assert settings.legacy_snapshot_taken == 1
	settings.save.assert_called_once_with(ignore_permissions=True)
	assert result["settings"]["enabled"] is True


def test_save_cannot_enable_before_cutover_suppression_is_verified():
	settings = _settings()
	payload = {**_payload(), "enabled": True}
	throw = Mock(side_effect=RuntimeError("gated"))
	with (
		patch.multiple(
			settings_api.frappe,
			session=SimpleNamespace(user="manager@example.test"),
			get_roles=Mock(return_value=["System Manager"]),
			has_permission=Mock(return_value=True),
			get_doc=Mock(return_value=settings),
			throw=throw,
		),
		patch.object(settings_api.frappe.db, "get_value"),
		patch.object(settings_api.frappe.db, "exists", return_value=True),
	):
		with pytest.raises(RuntimeError, match="gated"):
			settings_api._save_settings(
				{"version": 1, "expected_revision": settings_api._revision(settings), "settings": payload}
			)

	settings.save.assert_not_called()
	assert "suppression is verified" in throw.call_args.args[0]


def _payload():
	return {
		"version": 1,
		"enabled": False,
		"default_agent": None,
		"allowed_actions": [],
		"launcher_position": "Bottom Right",
		"launcher_style": "Icon Only",
		"voice_enabled": False,
	}


def _settings():
	values = {key: value for key, value in _payload().items() if key != "version"}
	values.update(
		allowed_actions="[]",
		policy_generation=0,
		cutover_status="Cutover Required",
		legacy_snapshot=None,
		legacy_snapshot_taken=0,
		save=Mock(),
	)
	return SimpleNamespace(**values)
