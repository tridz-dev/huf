"""An API key stops working when its owner is disabled (bench-less unit tests)."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from huf.api.v1 import auth

VERIFY = "huf.huf.doctype.huf_api_key.huf_api_key.verify_key"


def _key(owner="owner@example.com"):
	return SimpleNamespace(
		owner=owner,
		name="KEY-1",
		agent_restriction_mode="All",
		rate_limit_per_minute=None,
		_get_scopes_list=lambda: ["mcp:read"],
		_get_restricted_agents_list=lambda: [],
	)


def _resolve(enabled):
	request = SimpleNamespace(headers={"X-Huf-Api-Key": "huf_abc"})
	get_value = MagicMock(return_value=enabled)
	with (
		patch(VERIFY, return_value=_key()),
		patch.object(auth.frappe, "db", SimpleNamespace(get_value=get_value)),
		patch.object(auth, "RequestContext", lambda **kwargs: SimpleNamespace(**kwargs)),
	):
		return auth._resolve_api_key(request), get_value


def test_a_key_of_an_enabled_owner_resolves():
	context, get_value = _resolve(1)
	assert context is not None and context.user == "owner@example.com"
	get_value.assert_called_once_with("User", "owner@example.com", "enabled")


def test_a_key_of_a_disabled_owner_does_not_resolve():
	context, _ = _resolve(0)
	assert context is None


def test_a_key_of_a_missing_owner_does_not_resolve():
	context, _ = _resolve(None)
	assert context is None
