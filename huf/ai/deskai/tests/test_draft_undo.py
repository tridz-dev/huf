"""Undo of an auto-applied Studio draft edit: snapshot, hash guard, owner check, single use."""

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
from huf.ai.deskai.modes import approval_modes as am
from huf.ai.deskai.restore import draft_undo as du

USER = "user@example.test"
CONV = "conv-1"
APPROVAL = "a" * 43
PATH = "/api/method/huf.ai.deskai.restore.draft_undo.confirm_draft_undo"
BEFORE = [{"componentId": "root", "children": [{"componentId": "t", "componentProps": {"text": "Old"}}]}]
AFTER = [{"componentId": "root", "children": [{"componentId": "t", "componentProps": {"text": "New"}}]}]
EDITED_AGAIN = [{"componentId": "root", "children": [{"componentId": "t", "componentProps": {"text": "Mine"}}]}]


def raw(blocks):
	return json.dumps(blocks)


def snap(**changes):
	value = {
		"version": 1, "undo": du.UNDO_KIND, "kind": "studio_draft_patch", "page_name": "pg", "app_name": "app",
		"previous_draft": raw(BEFORE), "previous_sha256": du.digest(BEFORE), "applied_sha256": du.digest(AFTER),
		"conversation_id": CONV,
	}
	return {**value, **changes}


def throw(message, exc=Exception):
	raise exc(message)


@pytest.fixture
def world(monkeypatch):
	page = Mock()
	page.name, page.studio_app, page.is_standard = "pg", "app", 0
	page.modified, page.draft_blocks = "2026-12-01 10:00:00", raw(AFTER)
	page.save_draft = Mock(side_effect=lambda blocks, known_modified=None: setattr(page, "draft_blocks", blocks) or "2026-12-01 10:05:00")
	page.discard_draft = Mock(side_effect=lambda: setattr(page, "draft_blocks", None) or "2026-12-01 10:06:00")
	app = Mock()
	app.is_standard = 0
	source = {
		"name": APPROVAL, "actor": USER, "site": "s.test", "action_kind": "studio_draft_patch", "target_name": "pg",
		"status": "Applied", "approval_source": "auto_approved", "restore_snapshot": json.dumps(snap()),
	}
	settings = SimpleNamespace(
		enabled=1, default_agent=None, allowed_actions='["studio_draft_patch"]', launcher_position="bottom-right",
		launcher_style="icon", voice_enabled=0, cutover_status="Suppression Verified", policy_generation=1,
	)
	owner = {"value": USER}
	fake = SimpleNamespace(
		session=SimpleNamespace(user=USER),
		local=SimpleNamespace(site="s.test", request=SimpleNamespace(method="POST", path=PATH)),
		db=SimpleNamespace(
			get_value=lambda doctype, name, field=None, **kw: owner["value"] if doctype == "Agent Conversation" else None,
			exists=lambda *a, **kw: False, set_value=MagicMock(), sql=MagicMock(),
		),
		get_doc=lambda doctype, name=None, for_update=False: {du.SETTINGS_DOCTYPE: settings, "Studio Page": page, "Studio App": app}[doctype],
		throw=throw,
		whitelist=frappe.whitelist,
		AuthenticationError=frappe.AuthenticationError, PermissionError=frappe.PermissionError, ValidationError=frappe.ValidationError,
	)
	undone = MagicMock()
	monkeypatch.setattr(du, "frappe", fake)
	monkeypatch.setattr(claims, "frappe", fake)
	monkeypatch.setattr(du.action_claims, "load_restore_source", lambda _id: dict(source))
	monkeypatch.setattr(du.action_claims, "mark_undone", undone)
	return SimpleNamespace(page=page, source=source, fake=fake, owner=owner, undone=undone, settings=settings)


def test_undo_puts_the_previous_draft_back_without_an_approval_and_records_it(world):
	result = du.confirm_draft_undo(APPROVAL)
	assert result["status"] == "draft_restored"
	assert world.page.draft_blocks == raw(BEFORE)
	world.page.save_draft.assert_called_once_with(raw(BEFORE), known_modified="2026-12-01 10:00:00")
	world.undone.assert_called_once_with(APPROVAL, ("Applied",))


def test_undo_discards_the_draft_when_there_was_none_before(world):
	world.source["restore_snapshot"] = json.dumps(snap(previous_draft="", previous_sha256=""))
	du.confirm_draft_undo(APPROVAL)
	world.page.discard_draft.assert_called_once()
	world.page.save_draft.assert_not_called()
	world.undone.assert_called_once()


def test_changed_draft_is_refused_with_a_plain_message_and_not_touched(world):
	world.page.draft_blocks = raw(EDITED_AGAIN)
	with pytest.raises(frappe.ValidationError, match="The draft changed since; undo is no longer safe"):
		du.confirm_draft_undo(APPROVAL)
	assert world.page.draft_blocks == raw(EDITED_AGAIN)
	world.page.save_draft.assert_not_called()
	world.page.discard_draft.assert_not_called()
	world.undone.assert_not_called()


def test_a_discarded_or_published_draft_is_also_unsafe(world):
	world.page.draft_blocks = None
	with pytest.raises(frappe.ValidationError, match="undo is no longer safe"):
		du.confirm_draft_undo(APPROVAL)


def test_cannot_be_undone_twice(world):
	world.source["status"] = "Undone"
	with pytest.raises(frappe.ValidationError, match="already undone"):
		du.confirm_draft_undo(APPROVAL)
	world.page.save_draft.assert_not_called()


@pytest.mark.parametrize(
	"change",
	[{"approval_source": "human"}, {"status": "Failed"}, {"action_kind": "studio_publish_page"}, {"site": "other.test"}],
)
def test_only_an_applied_auto_approved_draft_edit_can_be_undone(world, change):
	world.source.update(change)
	with pytest.raises(frappe.ValidationError, match="cannot be undone"):
		du.confirm_draft_undo(APPROVAL)
	world.page.save_draft.assert_not_called()


def test_only_the_conversation_owner_who_made_the_request_can_undo(world):
	world.owner["value"] = "someone@else.test"
	with pytest.raises(frappe.PermissionError):
		du.confirm_draft_undo(APPROVAL)
	world.owner["value"] = USER
	world.fake.session.user = "someone@else.test"
	with pytest.raises(frappe.PermissionError):
		du.confirm_draft_undo(APPROVAL)
	world.page.save_draft.assert_not_called()


def test_route_requires_its_dedicated_post_endpoint_and_a_signed_in_user(world):
	world.fake.local.request = SimpleNamespace(method="GET", path=PATH)
	with pytest.raises(frappe.PermissionError):
		du.confirm_draft_undo(APPROVAL)
	world.fake.local.request = SimpleNamespace(method="POST", path="/api/method/frappe.client.set_value")
	with pytest.raises(frappe.PermissionError):
		du.confirm_draft_undo(APPROVAL)
	world.fake.local.request = None
	with pytest.raises(frappe.PermissionError):
		du.confirm_draft_undo(APPROVAL)
	world.fake.local.request = SimpleNamespace(method="POST", path=PATH)
	world.fake.session.user = "Guest"
	with pytest.raises(frappe.AuthenticationError):
		du.confirm_draft_undo(APPROVAL)


def test_disabled_policy_blocks_undo(world):
	world.settings.allowed_actions = "[]"
	with pytest.raises(frappe.PermissionError):
		du.confirm_draft_undo(APPROVAL)
	world.page.save_draft.assert_not_called()


def test_tampered_snapshot_is_not_restored(world):
	world.source["restore_snapshot"] = json.dumps(snap(previous_draft=raw(EDITED_AGAIN)))
	with pytest.raises(frappe.ValidationError, match="not intact"):
		du.confirm_draft_undo(APPROVAL)
	world.source["restore_snapshot"] = None
	with pytest.raises(frappe.ValidationError, match="No earlier version"):
		du.confirm_draft_undo(APPROVAL)


def test_confirm_path_is_listed_for_the_dedicated_route():
	assert PATH in du.CONFIRM_PATHS


def test_digest_ignores_key_order_and_treats_empty_as_none():
	assert du.digest('{"a":1,"b":2}') == du.digest('{"b":2,"a":1}')
	assert du.digest("") == "" and du.digest(None) == ""


# ---- the snapshot taken around an automatic apply ---------------------------------------------
def payload(app="app"):
	return {"action": {"target": {"docname": "pg"}, "args": {"app_name": app}}}


def test_capture_reads_the_current_draft_for_draft_kinds_only(monkeypatch):
	fake = SimpleNamespace(db=SimpleNamespace(get_value=lambda *a, **kw: SimpleNamespace(studio_app="app", draft_blocks=raw(BEFORE))))
	monkeypatch.setattr(du, "frappe", fake)
	before = du.capture_before("studio_draft_patch", payload())
	assert before["previous_draft"] == raw(BEFORE) and before["previous_sha256"] == du.digest(BEFORE)
	assert du.capture_before("studio_publish_page", payload()) is None
	assert du.capture_before("studio_draft_patch", payload(app="other")) is None
	assert du.capture_before("studio_draft_patch", {}) is None


def test_record_after_stores_the_hash_of_what_the_edit_produced(monkeypatch):
	fake = SimpleNamespace(db=SimpleNamespace(get_value=lambda *a, **kw: SimpleNamespace(studio_app="app", draft_blocks=raw(AFTER))))
	saved = MagicMock()
	monkeypatch.setattr(du, "frappe", fake)
	monkeypatch.setattr(du.action_claims, "save_undo_snapshot", saved)
	before = {"page_name": "pg", "app_name": "app", "previous_draft": raw(BEFORE), "previous_sha256": du.digest(BEFORE)}
	offer = du.record_after(APPROVAL, "studio_draft_patch", before, CONV)
	assert offer == {"kind": "studio_draft_undo", "source_approval_id": APPROVAL}
	stored = json.loads(saved.call_args.args[1])
	assert stored["applied_sha256"] == du.digest(AFTER) and stored["conversation_id"] == CONV
	saved.side_effect = RuntimeError("db down")
	assert du.record_after(APPROVAL, "studio_draft_patch", before, CONV) is None


def test_auto_apply_offers_draft_undo_and_keeps_the_pre_edit_snapshot(monkeypatch):
	calls = []
	monkeypatch.setattr(am.draft_undo, "capture_before", lambda kind, p: {"page_name": "pg"} if kind == "studio_draft_patch" else None)
	monkeypatch.setattr(am.draft_undo, "record_after", lambda aid, kind, before, conv: calls.append((aid, conv)) or {"kind": "studio_draft_undo", "source_approval_id": aid})
	fake = SimpleNamespace(
		session=SimpleNamespace(user=USER), local=SimpleNamespace(site="s.test", request=None),
		cache=lambda: {}, get_single=lambda name: {"max_approval_mode": "full"},
		db=SimpleNamespace(get_value=lambda *a, **kw: "deskai", sql=MagicMock(), commit=MagicMock()),
		get_attr=lambda method: (lambda payload: {"version": 1, "draft_only": True}),
		ValidationError=frappe.ValidationError, PermissionError=frappe.PermissionError, DoesNotExistError=frappe.DoesNotExistError,
	)
	fake.cache = lambda: SimpleNamespace(get_value=lambda key: json.dumps({"user": USER, "mode": "auto"}))
	monkeypatch.setattr(am, "frappe", fake)
	monkeypatch.setattr(am, "_is_dedicated_confirm", lambda method: True)
	proposal = {"version": 1, "status": "proposed", "applied": False, "kind": "studio_draft_patch", "approval_id": APPROVAL, "confirm": {"method": "m.confirm_x", "payload": {"action": {}}}}
	result = am.maybe_auto_apply(proposal, kind="studio_draft_patch", review={}, args={}, conversation_id=CONV)
	assert result["undo"] == {"kind": "studio_draft_undo", "source_approval_id": APPROVAL}
	assert calls == [(APPROVAL, CONV)]
