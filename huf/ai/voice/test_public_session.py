"""Bench-less regression tests for start_public_session and _origin_allowed.

Everything is patched, and each test runs in a tmp cwd so nothing depends on a
``logs/`` directory existing in the working directory."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe
import pytest

if isinstance(frappe, MagicMock):  # bench-less stub: decorators must not swallow the handler
	frappe.whitelist = lambda *a, **k: (lambda fn: fn)

from huf.ai.voice import api


class Rejected(Exception):
	pass


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
	monkeypatch.chdir(tmp_path)
	# Translation lookup needs a site cache; identity keeps the test bench-less.
	monkeypatch.setattr(api, "_", lambda s, *a, **k: s)


def _throw(message, exc=None):
	raise Rejected(message)


def _agent(**kw):
	base = dict(name="Some Agent", embed_enabled=1, publishable_key="pk_real", allowed_origins="https://ok.example")
	base.update(kw)
	return SimpleNamespace(**base)


def _call(agent_doc, key="pk_real", origin="https://ok.example", access=None, mint=None):
	access = access or MagicMock()
	mint = mint or MagicMock(return_value={"session_id": "s1"})
	with (
		patch.object(api.frappe, "get_doc", return_value=agent_doc),
		patch.object(api.frappe, "throw", side_effect=_throw),
		patch.object(api.frappe, "get_request_header", return_value=origin),
		patch.object(api, "assert_agent_access", access),
		patch.object(api, "_get_agent_voice_config", return_value=("litellm_realtime", {})),
		patch.object(api, "_mint_session", mint),
	):
		return api.start_public_session(key, "Some Agent"), access, mint


def test_wrong_publishable_key_is_rejected_cleanly():
	with pytest.raises(Rejected):
		_call(_agent(), key="pk_wrong")


@pytest.mark.parametrize("key", ["", None])
def test_missing_key_is_rejected(key):
	with pytest.raises(Rejected):
		_call(_agent(), key=key)


def test_agent_without_stored_key_never_matches_empty_key():
	with pytest.raises(Rejected):
		_call(_agent(publishable_key=""), key="")


def test_embed_disabled_agent_is_rejected_even_with_right_key():
	with pytest.raises(Rejected):
		_call(_agent(embed_enabled=0))


def test_unknown_agent_gives_same_permission_error_path():
	with (
		patch.object(api.frappe, "get_doc", side_effect=frappe.DoesNotExistError),
		patch.object(api.frappe, "throw", side_effect=_throw),
	):
		with pytest.raises(Rejected, match="Not permitted"):
			api.start_public_session("pk_real", "Nope")


def test_guest_not_allowed_by_agent_access_propagates():
	access = MagicMock(side_effect=Rejected("guest denied"))
	with pytest.raises(Rejected, match="guest denied"):
		_call(_agent(), access=access)


def test_origin_not_on_allowlist_is_rejected():
	with pytest.raises(Rejected, match="Origin not permitted"):
		_call(_agent(), origin="https://evil.example")


def test_missing_origin_is_rejected():
	with pytest.raises(Rejected, match="Origin not permitted"):
		_call(_agent(), origin=None)


def test_happy_path_mints_embed_session_without_leaking_key():
	result, access, mint = _call(_agent())
	assert result == {"session_id": "s1"}
	access.assert_called_once()
	assert access.call_args.kwargs["user"] == "Guest"
	assert mint.call_args.kwargs["user_ref"] == "embed:Some Agent"
	assert "pk_real" not in repr(mint.call_args.args[1:]) and "pk_real" not in repr(mint.call_args.kwargs)


@pytest.mark.parametrize(
	"origin,allowed,expected",
	[
		("https://example.com", "https://example.com", True),
		("HTTPS://Example.COM", "https://example.com", True),
		("https://evil-example.com", "https://example.com", False),
		("https://example.com.evil.io", "https://example.com", False),
		("http://example.com", "https://example.com", False),
		("https://example.com:8443", "https://example.com", False),
		("https://b.io", "https://a.io\n\n  https://b.io  \n", True),
		("", "https://a.io", False),
		("https://a.io", "", False),
		("https://a.io", None, False),
		("https://a.io", "a.io", False),
	],
)
def test_origin_allowed_compares_scheme_and_host_exactly(origin, allowed, expected):
	assert api._origin_allowed(origin, allowed) is expected
