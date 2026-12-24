"""Approval modes: mode x risk matrix, ceiling clamp, voice cap, and the unchanged confirm path."""

# ruff: noqa: S101

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import frappe
import pytest

if isinstance(frappe.whitelist, Mock):
	frappe.whitelist = lambda **kwargs: lambda function: function

from huf.ai.deskai import action_claims as claims
from huf.ai.deskai.action_policy import hash_arguments
from huf.ai.deskai import action_registry
from huf.ai.deskai.modes import approval_modes as am
from huf.ai.deskai.contracts import ContractError

USER = "user@example.test"
CONV = "conv-1"


class FakeCache(dict):
	def get_value(self, key):
		return self.get(key)

	def set_value(self, key, value, expires_in_sec=None):
		self[key] = value


def make_frappe(*, ceiling="full", channel="deskai", stored="full", status="Pending", confirm=None):
	cache = FakeCache()
	if stored is not None:
		cache[am._mode_key(CONV)] = json.dumps({"user": USER, "mode": stored})
	return SimpleNamespace(
		session=SimpleNamespace(user=USER),
		local=SimpleNamespace(site="s.test", request=None),
		cache=lambda: cache,
		get_single=lambda name: {"max_approval_mode": ceiling},
		db=SimpleNamespace(
			get_value=lambda doctype, name, field=None, **kw: channel if doctype == "Agent Conversation" else status,
			sql=MagicMock(),
			commit=MagicMock(),
		),
		get_attr=lambda method: confirm,
		ValidationError=frappe.ValidationError,
		PermissionError=frappe.PermissionError,
		DoesNotExistError=frappe.DoesNotExistError,
	)


@pytest.fixture
def patch_frappe(monkeypatch):
	def apply(**kwargs):
		fake = make_frappe(**kwargs)
		monkeypatch.setattr(am, "frappe", fake)
		monkeypatch.setattr(claims, "frappe", fake)
		return fake

	return apply


RISK_OF = {
	"reversible": {"studio_draft_text", "studio_draft_patch", "studio_app_draft_create", "report_builder_save"},
	"risky": {"studio_publish_page", "web_page_create", "desk_page_register", "app_blueprint_create"},
	"destructive": {"studio_restore_page"},
}


@pytest.mark.parametrize(
	("mode", "risk", "expected"),
	[
		("ask", "reversible", False), ("ask", "risky", False), ("ask", "destructive", False),
		("auto", "reversible", True), ("auto", "risky", False), ("auto", "destructive", False),
		("full", "reversible", True), ("full", "risky", True), ("full", "destructive", False),
	],
)
def test_mode_risk_matrix(mode, risk, expected):
	assert am.allows_auto(mode, risk) is expected


def test_kind_risk_table_matches_registered_specs():
	for risk, kinds in RISK_OF.items():
		for kind in kinds:
			assert action_registry.KIND_RISK[kind] == risk
	for kind in action_registry.kinds():
		assert action_registry.get(kind).risk in action_registry.RISKS


def test_unlisted_kind_defaults_to_destructive(monkeypatch):
	monkeypatch.setattr(action_registry, "_REGISTRY", dict(action_registry._REGISTRY))
	assert action_registry.register("brand_new_kind", None, "brand_new_kind", True).risk == "destructive"
	with pytest.raises(ContractError):
		action_registry.register("odd", None, "odd", True, "harmless")


def test_changing_the_home_page_always_shows_its_card():
	assert am.classify("builder_publish_page", {"becomes_home": False}) == "risky"
	assert am.classify("builder_publish_page", {"becomes_home": True}) == "destructive"


def test_classify_refines_from_review():
	assert am.classify("web_page_create", {"published": False}) == "reversible"
	assert am.classify("web_page_create", {"published": True}) == "risky"
	assert am.classify("studio_app_draft_create", {"mode": "add_pages"}) == "risky"
	assert am.classify("studio_app_draft_create", {"mode": "create_app"}) == "reversible"


@pytest.mark.parametrize(
	("ceiling", "stored", "expected"),
	[("ask", "full", "ask"), ("auto", "full", "auto"), ("auto", "ask", "ask"), ("full", "full", "full"),
	 ("full", "bogus", "ask"), ("weird", "full", "ask")],
)
def test_mode_is_clamped_to_ceiling(patch_frappe, ceiling, stored, expected):
	patch_frappe(ceiling=ceiling, stored=stored)
	assert am.effective_mode(CONV) == expected


def test_missing_other_user_and_non_chat_channels_are_ask(patch_frappe):
	patch_frappe(stored=None)
	assert am.effective_mode(CONV) == "ask"
	fake = patch_frappe()
	fake.session.user = "other@example.test"
	assert am.effective_mode(CONV) == "ask"
	patch_frappe(channel="deskai-voice")
	assert am.effective_mode(CONV) == "ask"  # voice is capped at ask
	assert am.effective_mode(CONV, channel="voice") == "ask"


def proposal(kind):
	return {
		"version": 1, "status": "proposed", "applied": False, "kind": kind, "approval_id": "a" * 43,
		"review": {}, "artifact": {},
		"confirm": {"method": "m.confirm_x", "payload": {"approval_id": "a" * 43}},
	}


def run(kind, review=None):
	return am.maybe_auto_apply(proposal(kind), kind=kind, review=review or {}, args={}, conversation_id=CONV)


@pytest.mark.parametrize(
	("mode", "kind", "applies"),
	[
		("ask", "studio_draft_patch", False), ("ask", "studio_publish_page", False),
		("auto", "studio_draft_patch", True), ("auto", "report_builder_save", True),
		("auto", "studio_publish_page", False), ("auto", "web_page_create", False),
		("full", "studio_publish_page", True), ("full", "desk_page_register", True),
		("full", "studio_restore_page", False),
	],
)
def test_auto_apply_follows_the_matrix(patch_frappe, mode, kind, applies):
	confirm = MagicMock(return_value={"version": 1, "draft_only": True})
	fake = patch_frappe(stored=mode, confirm=confirm)
	result = run(kind)
	if applies:
		assert result["status"] == "auto_applied" and result["applied"] is True
		assert "confirm" not in result
		confirm.assert_called_once()
		assert any("auto_approved" in str(c) for c in fake.db.sql.call_args_list)
	else:
		assert result["status"] == "proposed" and "confirm" in result
		confirm.assert_not_called()


def test_confirm_runs_inside_the_dedicated_endpoint_scope_and_restores_request(patch_frappe):
	seen = {}

	def confirm(payload):
		seen["path"] = am.frappe.local.request.path
		seen["method"] = am.frappe.local.request.method
		return {"version": 1}

	fake = patch_frappe(stored="auto", confirm=confirm)
	run("studio_draft_patch")
	assert seen == {"path": "/api/method/m.confirm_x", "method": "POST"}
	assert fake.local.request is None


def test_expired_binding_is_rejected_and_card_is_kept(patch_frappe):
	def confirm(payload):
		raise ContractError("approval has expired")

	patch_frappe(stored="auto", confirm=confirm, status="Pending")
	result = run("studio_draft_patch")
	assert result["status"] == "proposed"
	assert result["auto_approval"] == {"applied": False, "reason": "approval has expired"}


def _record(**changes):
	value = {
		"actor": USER, "site": "s.test", "action_kind": "studio_draft_patch", "target_doctype": "Studio Page",
		"target_name": "p", "context_id": "c", "expected_revision": "R", "arguments_hash": "",
		"idempotency_key": "k", "policy_generation": 1, "expires_at": 4_000_000_000, "status": "Pending",
	}
	value.update(changes)
	return SimpleNamespace(**value)


def _action(revision):
	return {
		"version": 1, "kind": "studio_draft_patch", "target": {"doctype": "Studio Page", "docname": "p"},
		"args": {"ops": []}, "context_id": "c", "expected_revision": revision, "idempotency_key": "k",
	}


def test_stale_revision_through_real_claim_is_rejected(patch_frappe):
	fake = patch_frappe(stored="auto")
	fake.db.sql = MagicMock(return_value=[_record(arguments_hash=hash_arguments({"ops": []}))])
	fake.get_attr = lambda method: (lambda payload: claims.claim_approval("a" * 43, _action("NEWER"), policy_generation=1, now=10))
	result = run("studio_draft_patch")
	assert result["status"] == "proposed" and result["auto_approval"]["applied"] is False
	assert not any("auto_approved" in str(c) for c in fake.db.sql.call_args_list)


def test_expired_approval_through_real_claim_is_rejected(patch_frappe):
	fake = patch_frappe(stored="auto")
	fake.db.sql = MagicMock(return_value=[_record(arguments_hash=hash_arguments({"ops": []}), expires_at=5)])
	fake.get_attr = lambda method: (lambda payload: claims.claim_approval("a" * 43, _action("R"), policy_generation=1, now=10))
	result = run("studio_draft_patch")
	assert "expired" in result["auto_approval"]["reason"]


def test_policy_generation_drift_is_rejected(patch_frappe):
	fake = patch_frappe(stored="auto")
	fake.db.sql = MagicMock(return_value=[_record(arguments_hash=hash_arguments({"ops": []}))])
	fake.get_attr = lambda method: (lambda payload: claims.claim_approval("a" * 43, _action("R"), policy_generation=2, now=10))
	assert run("studio_draft_patch")["auto_approval"]["applied"] is False


def test_no_permission_is_still_refused(patch_frappe):
	def confirm(payload):
		raise frappe.PermissionError("no write access")

	fake = patch_frappe(stored="full", confirm=confirm, status="Pending")
	result = run("studio_publish_page")
	assert result["status"] == "proposed" and result["auto_approval"]["applied"] is False
	assert not any("auto_approved" in str(c) for c in fake.db.sql.call_args_list)


def test_failure_after_claim_is_final_error(patch_frappe):
	def confirm(payload):
		raise ContractError("target changed")

	patch_frappe(stored="auto", confirm=confirm, status="Failed")
	result = run("studio_draft_patch")
	assert result["status"] == "error" and result["applied"] is False


def test_publish_undo_is_offered_only_with_a_restore_point(patch_frappe):
	patch_frappe(stored="full", confirm=lambda p: {"restore": {"available": True}})
	assert run("studio_publish_page")["undo"]["kind"] == "studio_restore_page"
	patch_frappe(stored="full", confirm=lambda p: {"restore": {"available": False}})
	assert run("studio_publish_page")["undo"] is None


def test_deadline_is_passed_to_kinds_that_need_it(patch_frappe, monkeypatch):
	monkeypatch.setattr(claims, "approval_expires_at", lambda approval_id: 1234)
	received = {}
	patch_frappe(stored="full", confirm=lambda p: received.update(p) or {"version": 1})
	run("app_blueprint_create")
	assert received["reviewed_expires_at"] == 1234


def test_set_conversation_mode_requires_owner_and_chat_channel(patch_frappe):
	fake = patch_frappe(stored=None)

	def throw(message, exc=Exception):
		raise exc(message)

	fake.throw = throw
	fake.AuthenticationError = frappe.AuthenticationError
	fake.local.request = None
	with pytest.raises(frappe.PermissionError):  # an agent tool or server code, no browser request
		am.set_conversation_mode(CONV, "auto")
	fake.local.request = SimpleNamespace(method="POST", path=am.SET_MODE_PATH)
	fake.db.get_value = lambda doctype, name, fields=None, as_dict=False: SimpleNamespace(owner="x@y.z", channel="deskai")
	with pytest.raises(frappe.PermissionError):
		am.set_conversation_mode(CONV, "auto")
	fake.db.get_value = lambda doctype, name, fields=None, as_dict=False: SimpleNamespace(owner=USER, channel="voice")
	with pytest.raises(frappe.PermissionError):
		am.set_conversation_mode(CONV, "auto")
	with pytest.raises(frappe.ValidationError):
		am.set_conversation_mode(CONV, "yolo")


@pytest.fixture(autouse=True)
def _fake_confirm_routes_qualify(request, monkeypatch):
	# Tests drive auto-apply with made-up confirm routes; the allowlist itself is tested in TestHardening.
	if request.node.cls is None or request.node.cls.__name__ != "TestHardening":
		monkeypatch.setattr(am, "_is_dedicated_confirm", lambda method: True)


class TestHardening:
	def test_only_dedicated_deskai_confirm_routes_qualify(self):
		from huf.ai.deskai.modes import approval_modes as am

		assert am._is_dedicated_confirm("huf.ai.deskai.restore.studio_patch_api.confirm_studio_patch")
		assert am._is_dedicated_confirm("huf.ai.deskai.report_action_api.confirm_report_save")
		assert not am._is_dedicated_confirm("frappe.client.delete")
		assert not am._is_dedicated_confirm("huf.ai.deskai.restore.studio_patch_api.propose_studio_patch")
		assert not am._is_dedicated_confirm("huf.ai.deskai.nope.confirm_x")
		assert not am._is_dedicated_confirm(None)


def test_confirmation_scope_keeps_session_cookie_for_publish_verification():
	previous = SimpleNamespace(method="POST", path="/api/method/x", cookies={"sid": "abc"}, host_url="http://site.test:8000/")
	frappe.local.request = previous
	try:
		with am._confirmation_scope("huf.ai.deskai.studio_publish_api.confirm_studio_publish"):
			inner = frappe.local.request
			assert inner.path == "/api/method/huf.ai.deskai.studio_publish_api.confirm_studio_publish"
			assert inner.cookies.get("sid") == "abc"
			assert inner.host_url == "http://site.test:8000/"
		assert frappe.local.request is previous
	finally:
		frappe.local.request = None
