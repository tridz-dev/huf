"""Pure tests: steer ownership rules and session.stamp_context tenant isolation (frappe mocked)."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe
import pytest

from huf.ai.deskai import steer
from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.tools import session

@pytest.fixture(autouse=True)
def _site_context():
	"""frappe.throw and friends need a bound frappe.local; bind a bare one (no DB connection) when absent."""
	try:
		bound = bool(frappe.local.site)
	except Exception:
		bound = False
	if bound:
		yield
		return
	import os

	sites = os.environ.get("HUF_SITES_PATH") or os.path.join(os.path.dirname(frappe.__file__), "..", "..", "..", "sites")
	frappe.init("happiol-test.localhost", sites_path=os.path.abspath(sites), force=True)
	try:
		yield
	finally:
		frappe.destroy()



def _row(**kw):
	return SimpleNamespace(**kw)


def _get_value(run, conv):
	def fn(doctype, name, fields=None, as_dict=False):
		return run if doctype == "Agent Run" else conv
	return fn


def _patched(user, run, conv):
	return (
		patch.object(steer, "_user", return_value=user),
		patch.object(steer.frappe, "db", MagicMock(get_value=MagicMock(side_effect=_get_value(run, conv))), create=True),
	)


def test_sanitize_strips_tags_controls_and_non_strings():
	assert steer.sanitize("<b>hi</b>\x00\r\n\n\n\nx") == "hi\n\nx"
	assert steer.sanitize(5) == "" and steer.sanitize("a" * 9000) == "a" * steer.MAX_CHARS


def test_owns_run_other_users_run_denied():
	run, conv = _row(owner="a@x", conversation="C"), _row(owner="a@x", channel="deskai")
	with patch.object(steer.frappe, "db", MagicMock(get_value=MagicMock(side_effect=_get_value(run, conv))), create=True):
		assert steer._owns_run("R", "a@x") is True
		assert steer._owns_run("R", "b@x") is False


def test_owns_run_conversation_owner_allowed_current_behaviour():
	run, conv = _row(owner="system", conversation="C"), _row(owner="a@x", channel="deskai")
	with patch.object(steer.frappe, "db", MagicMock(get_value=MagicMock(side_effect=_get_value(run, conv))), create=True):
		assert steer._owns_run("R", "a@x") is True
		assert steer._owns_run("R", "b@x") is False


def test_owns_run_non_deskai_channel_or_missing_rows_denied():
	run = _row(owner="a@x", conversation="C")
	with patch.object(steer.frappe, "db", MagicMock(get_value=MagicMock(side_effect=_get_value(run, _row(owner="a@x", channel="whatsapp")))), create=True):
		assert steer._owns_run("R", "a@x") is False
	with patch.object(steer.frappe, "db", MagicMock(get_value=MagicMock(side_effect=_get_value(None, None))), create=True):
		assert steer._owns_run("R", "a@x") is False
	with patch.object(steer.frappe, "db", MagicMock(get_value=MagicMock(side_effect=_get_value(run, None))), create=True):
		assert steer._owns_run("R", "a@x") is False


def test_enqueue_refuses_other_user_without_touching_cache():
	run, conv = _row(owner="a@x", conversation="C"), _row(owner="a@x", channel="deskai")
	u, g = _patched("b@x", run, conv)
	cache = MagicMock()
	with u, g, patch.object(steer.frappe, "cache", return_value=cache, create=True), pytest.raises(frappe.PermissionError):
		steer.enqueue("R", "hijack")
	cache.rpush.assert_not_called()


def test_enqueue_guest_and_bad_run_id_and_empty_text():
	with patch.object(steer, "_user", return_value=None), pytest.raises(frappe.AuthenticationError):
		steer.enqueue("R", "x")
	run, conv = _row(owner="a@x", conversation="C"), _row(owner="a@x", channel="deskai")
	u, g = _patched("a@x", run, conv)
	with u, g:
		with pytest.raises(frappe.PermissionError):
			steer.enqueue("  ", "x")
		with pytest.raises(frappe.PermissionError):
			steer.enqueue(None, "x")
		with pytest.raises(frappe.ValidationError):
			steer.enqueue("R", "<i></i>")


def test_enqueue_owner_queues_with_user_and_respects_limit():
	run, conv = _row(owner="a@x", conversation="C"), _row(owner="a@x", channel="deskai")
	u, g = _patched("a@x", run, conv)
	cache = MagicMock()
	cache.llen.side_effect = [0, 1]
	with u, g, patch.object(steer.frappe, "cache", return_value=cache, create=True):
		res = steer.enqueue("R", "<b>go</b>")
	assert res == {"queued": True, "pending": 1, "text": "go"}
	key, payload = cache.rpush.call_args.args
	assert key == "huf_deskai_steer:R" and '"user": "a@x"' in payload
	cache.llen.side_effect = None
	cache.llen.return_value = steer.MAX_MESSAGES
	with u, g, patch.object(steer.frappe, "cache", return_value=cache, create=True), pytest.raises(frappe.ValidationError):
		steer.enqueue("R", "more")


def test_guidance_status_denied_for_other_user_and_guest():
	run, conv = _row(owner="a@x", conversation="C"), _row(owner="a@x", channel="deskai")
	u, g = _patched("b@x", run, conv)
	with u, g, pytest.raises(frappe.PermissionError):
		steer.guidance_status("R")
	with patch.object(steer, "_user", return_value=None), pytest.raises(frappe.PermissionError):
		steer.guidance_status("R")


def test_drain_decodes_skips_garbage_and_never_raises():
	cache = MagicMock()
	cache.llen.return_value = 3
	cache.lpop.side_effect = [b'{"text": "<b>one</b>"}', "not json", '{"text": ""}', None]
	with patch.object(steer.frappe, "cache", return_value=cache, create=True):
		assert steer.drain("R") == ["one"]
	assert steer.drain("") == []
	with patch.object(steer.frappe, "cache", side_effect=RuntimeError, create=True):
		assert steer.drain("R") == []


# --------------------------------------------------------------------------- stamp_context
def _ctx(**kw):
	base = {"version": 1, "context_id": "c1", "site": "s1", "user": "a@x", "route": "/app", "doctype": None, "docname": None, "modified": None}
	return {**base, **kw}


def _stamp(ctx, user="a@x", site="s1", conv="CONV"):
	cache = MagicMock()
	with (
		patch.object(session.frappe, "session", SimpleNamespace(user=user), create=True),
		patch.object(session.frappe, "local", SimpleNamespace(site=site), create=True),
		patch.object(session.frappe, "cache", return_value=cache, create=True),
	):
		return session.stamp_context(conv, ctx), cache


def test_stamp_refuses_other_user_and_other_site_without_caching():
	for ctx, kw in ((_ctx(user="victim@x"), {}), (_ctx(site="other"), {})):
		cache = MagicMock()
		with (
			patch.object(session.frappe, "session", SimpleNamespace(user="a@x"), create=True),
			patch.object(session.frappe, "local", SimpleNamespace(site="s1"), create=True),
			patch.object(session.frappe, "cache", return_value=cache, create=True),
			pytest.raises(ContractError, match="does not match"),
		):
			session.stamp_context("CONV", ctx)
		cache.set_value.assert_not_called()


def test_stamp_requires_auth_and_conversation_id():
	with pytest.raises(session.ToolError):
		_stamp(_ctx(), user="Guest")
	with pytest.raises(ContractError):
		_stamp(_ctx(), conv="  ")


def test_stamp_drops_empty_elements_dialogs_page_and_selection_and_stores_bound_payload():
	data, cache = _stamp(_ctx(elements=[], dialogs=[{}], page={}, selection={"kind": "text", "text": "t"}))
	assert not ({"elements", "dialogs", "page", "selection"} & set(data))
	key, payload = cache.set_value.call_args.args
	assert key == "huf_deskai_ctx:CONV"
	assert '"user": "a@x"' in payload and '"site": "s1"' in payload
	assert cache.set_value.call_args.kwargs["expires_in_sec"] == session.STAMP_TTL


def test_stamp_keeps_non_empty_sanitized_elements():
	data, _ = _stamp(_ctx(elements=[{"fieldname": "password", "value": "x"}, {"value": {}}]))
	assert data["elements"] == [{"fieldname": "password", "value": "***"}]
