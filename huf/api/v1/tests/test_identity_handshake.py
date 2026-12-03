"""Capability handshake on GET /me (bench-less unit tests)."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.endpoints import identity

MODULE = "huf.api.v1.endpoints.identity"


def _context(user="alice@example.com", mode=AuthMode.API_KEY):
	return RequestContext(user=user, auth_mode=mode)


def _call(context):
	fake_db = SimpleNamespace(get_value=MagicMock(return_value="Alice"))
	with (
		patch(f"{MODULE}.frappe", SimpleNamespace(db=fake_db)),
		patch(f"{MODULE}.get_user_huf_role", return_value="Huf Manager"),
		patch(f"{MODULE}.get_user_capabilities", return_value=["agent.use"]),
	):
		return identity.handle_me(context)


def test_me_keeps_existing_keys_and_adds_handshake_flags():
	body = _call(_context())
	assert body["user"] == "alice@example.com"
	assert body["display_name"] == "Alice"
	assert body["huf_role"] == "Huf Manager"
	assert body["capabilities"] == ["agent.use"]
	assert body["auth_type"] == "api_key"
	assert body["api_version"] == "v1"
	assert body["features"] == sorted(identity.FEATURES)


def test_features_are_sorted_and_unique():
	features = _call(_context())["features"]
	assert features == sorted(set(features))
	assert {"api_key", "device_login"} <= set(features)


def test_display_name_falls_back_to_user_when_full_name_missing():
	fake_db = SimpleNamespace(get_value=MagicMock(return_value=None))
	with (
		patch(f"{MODULE}.frappe", SimpleNamespace(db=fake_db)),
		patch(f"{MODULE}.get_user_huf_role", return_value=None),
		patch(f"{MODULE}.get_user_capabilities", return_value=[]),
	):
		body = identity.handle_me(_context("bob@example.com", AuthMode.SESSION))
	assert body["display_name"] == "bob@example.com"
	assert body["auth_type"] == "session"
	fake_db.get_value.assert_called_once_with("User", "bob@example.com", "full_name")


def test_role_and_capabilities_resolve_the_context_user_not_session():
	fake_db = SimpleNamespace(get_value=MagicMock(return_value="Bob"))
	role = MagicMock(return_value="Huf User")
	caps = MagicMock(return_value=[])
	with (
		patch(f"{MODULE}.frappe", SimpleNamespace(db=fake_db)),
		patch(f"{MODULE}.get_user_huf_role", role),
		patch(f"{MODULE}.get_user_capabilities", caps),
	):
		identity.handle_me(_context("bob@example.com"))
	role.assert_called_once_with("bob@example.com")
	caps.assert_called_once_with("bob@example.com")


def test_api_version_constant_matches_contract():
	assert identity.API_VERSION == "v1"


@pytest.mark.parametrize("flag", ["api_key", "device_login"])
def test_legacy_auth_flags_remain_advertised(flag):
	# Regression guard: removing these would break existing device-secret clients.
	assert flag in identity.FEATURES


def test_auth_matrix_documents_every_advertised_feature():
	# Docs drift guard: each flag served by GET /me must be listed in the auth matrix.
	doc = Path(__file__).resolve().parents[4] / "docs" / "developer" / "auth-matrix.md"
	text = doc.read_text(encoding="utf-8")
	for feature in identity.FEATURES:
		assert f"`{feature}`" in text
