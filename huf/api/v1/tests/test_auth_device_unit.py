"""Pure-logic tests for device login + OAuth resolver (bench-less)."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from huf.api.v1 import auth, registry
from huf.api.v1.context import AuthMode
from huf.api.v1.endpoints import auth_device as dev
from huf.api.v1.errors import ValidationError


def test_normalize_user_code():
	assert dev.normalize_user_code(" abcd-efgh ") == "ABCDEFGH"
	assert dev.normalize_user_code(None) == ""


def test_parse_scopes_defaults_dedupes_and_rejects_unknown():
	assert dev._parse_scopes(None) == list(dev.DEFAULT_SCOPES)
	assert dev._parse_scopes(["agents:read", "agents:read"]) == ["agents:read"]
	assert dev._parse_scopes("agents:read runs:read") == ["agents:read", "runs:read"]
	assert dev._parse_scopes('["agents:read"]') == ["agents:read"]
	with pytest.raises(ValidationError):
		dev._parse_scopes(["nope:all"])
	with pytest.raises(ValidationError):
		dev._parse_scopes([1])
	with pytest.raises(ValidationError):
		dev._parse_scopes([" "])


def test_default_scopes_are_all_allowed():
	from huf.api.v1.scopes import ALLOWED_SCOPES

	assert set(dev.DEFAULT_SCOPES) <= ALLOWED_SCOPES


def test_user_code_alphabet_has_no_ambiguous_characters():
	assert not set("01OILU") & set(dev.USER_CODE_ALPHABET)


def test_device_routes_registered_with_correct_auth():
	by_id = {r.operation_id: r for r in registry.ROUTES}
	assert by_id["deviceCode"].requires_auth is False
	assert by_id["deviceToken"].requires_auth is False
	assert by_id["deviceLookup"].requires_auth is True
	assert by_id["deviceApprove"].requires_auth is True
	assert by_id["deviceApprove"].method == "POST"


@pytest.mark.parametrize(
	"token_scopes,expected",
	[
		("all", None),
		("openid all", None),
		("openid", []),
		("agents:read runs:read bogus", ["agents:read", "runs:read"]),
		("", []),
		(None, []),
	],
)
def test_oauth_scope_mapping_only_reduces(token_scopes, expected):
	assert auth._oauth_credential_scopes(token_scopes) == expected


def _req(value):
	return SimpleNamespace(headers={auth.OAUTH_HEADER: value} if value is not None else {})


@pytest.mark.parametrize("header", [None, "", "Bearer", "Basic abc", "Bearer   "])
def test_oauth_resolver_ignores_missing_or_malformed_header(header):
	assert auth._resolve_oauth(_req(header)) is None


def _patched_frappe(row, enabled=1):
	f = SimpleNamespace()
	f.db = SimpleNamespace(get_value=lambda dt, *a, **k: row if dt == "OAuth Bearer Token" else enabled)
	f.utils = SimpleNamespace(
		now_datetime=lambda: __import__("datetime").datetime(2026, 1, 1),
		get_datetime=lambda v: v,
	)
	return f


def test_oauth_resolver_accepts_active_token():
	import datetime

	row = SimpleNamespace(
		name="t1", user="a@x.com", scopes="agents:read", status="Active",
		expiration_time=datetime.datetime(2027, 1, 1),
	)
	with patch.object(auth, "frappe", _patched_frappe(row)):
		ctx = auth._resolve_oauth(_req("bearer tok"))
	assert ctx.user == "a@x.com"
	assert ctx.auth_mode == AuthMode.OAUTH
	assert ctx.credential_scopes == ["agents:read"]


@pytest.mark.parametrize(
	"status,exp,enabled",
	[("Revoked", "2027-01-01", 1), ("Active", "2025-01-01", 1), ("Active", None, 0)],
)
def test_oauth_resolver_rejects_revoked_expired_or_disabled(status, exp, enabled):
	import datetime

	exp = datetime.datetime.fromisoformat(exp) if exp else None
	row = SimpleNamespace(name="t1", user="a@x.com", scopes="all", status=status, expiration_time=exp)
	with patch.object(auth, "frappe", _patched_frappe(row, enabled)):
		assert auth._resolve_oauth(_req("Bearer tok")) is None


def test_oauth_resolver_unknown_token_falls_through():
	with patch.object(auth, "frappe", _patched_frappe(None)):
		assert auth._resolve_oauth(_req("Bearer nope")) is None
