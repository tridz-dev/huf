"""Checks for the Studio app approval and native page contract."""

# ruff: noqa: S101

from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import frappe
import pytest

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring import api, drafts


def test_confirmation_applies_the_same_plan_that_was_reviewed(monkeypatch):
	plan = {
		"title": "Library",
		"slug": "library",
		"pages": [
			{
				"title": "Home",
				"route": "/",
				"intro": "Find loans",
				"sections": [
					{"heading": "Active loans", "body": "Review active loans"},
				],
			}
		],
	}
	action = {"target": {"docname": "library"}, "args": {"blueprint": plan}}
	monkeypatch.setattr(api, "_request", lambda *args, **kwargs: ({"approval_id": "review", "reviewed_expires_at": 1700}, action))
	monkeypatch.setattr(api, "_require_policy", lambda kind: 3)
	monkeypatch.setattr(
		api,
		"frappe",
		SimpleNamespace(
			local=SimpleNamespace(
				request=SimpleNamespace(
					method="POST",
					path=f"/api/method/{api.CONFIRM_METHOD}",
				)
			)
		),
	)
	issue = Mock(return_value="review")
	claim = Mock()
	create = Mock(return_value={"preview_url": "/dev/library"})
	monkeypatch.setattr(api.action_claims, "issue_approval", issue)
	monkeypatch.setattr(api.action_claims, "approval_expires_at", lambda approval_id: 1700)
	monkeypatch.setattr(api.action_claims, "approval_remaining_seconds", lambda approval_id: 600)
	monkeypatch.setattr(api.action_claims, "claim_approval", claim)
	monkeypatch.setattr(api.action_claims, "recorded_outcome", lambda approval_id: nullcontext())
	monkeypatch.setattr(api, "create_draft", create)
	proposal = api.propose_studio_app_draft()
	assert proposal["approval_id"] == "review"
	# The review carries the deadline the card sends back, like the native app review.
	assert proposal["expires_at"] == 1700 and proposal["remaining_seconds"] == 600
	create.assert_not_called()
	assert api.confirm_studio_app_draft()["preview_url"] == "/dev/library"
	claim.assert_called_once_with(
		"review", issue.call_args.args[0], policy_generation=3, expected_expires_at=1700
	)
	create.assert_called_once_with(plan)
	action["target"]["docname"] = "different"
	with pytest.raises(ContractError, match="reviewed target"):
		api._review(action)


def test_non_confirmation_route_cannot_create_draft(monkeypatch):
	def throw(message, error):
		raise error(message)

	monkeypatch.setattr(
		api,
		"frappe",
		SimpleNamespace(
			local=SimpleNamespace(
				request=SimpleNamespace(method="POST", path="/api/method/frappe.client.insert")
			),
			throw=throw,
			PermissionError=frappe.PermissionError,
		),
	)
	with pytest.raises(frappe.PermissionError, match="dedicated confirmation endpoint"):
		api.confirm_studio_app_draft()


def test_create_draft_persists_native_list_resources(monkeypatch):
	created = []
	app = SimpleNamespace(name="library", app_name="library", route="library")
	page = SimpleNamespace(name="library-home", route="/", modified="2026-12-07")
	responses = [app, page]

	class FakeDoc:
		def __init__(self, data):
			self.data = data
			self.name = data.get("app_name", "library-home")
			self.app_name = data.get("app_name")
			self.route = data.get("route", "/")

		def insert(self):
			created.append(self.data)
			return responses.pop(0)

	def exists(doctype, name=None):
		if doctype == "DocType":
			return name in {"Studio App", "Studio Page", "Studio Page Resource"}
		return False

	db = SimpleNamespace(exists=exists)
	fake_frappe = SimpleNamespace(db=db, has_permission=lambda *args, **kwargs: True, get_doc=FakeDoc)
	monkeypatch.setattr(drafts, "frappe", fake_frappe)
	monkeypatch.setattr(
		drafts,
		"validate_plan",
		lambda value: {
			"version": 2,
			"app": {"title": "Library", "slug": "library"},
			"pages": [{"id": "home", "title": "Home", "route": "/", "guest_access": False}],
		},
	)
	resources = [{"name": "deskai-library-home-books", "resource_type": "Document List"}]
	monkeypatch.setattr(
		drafts,
		"_compile_draft_pages",
		lambda review: [{"blocks": [{"componentName": "div"}], "resources": resources}],
	)

	result = drafts.create_draft({})

	assert result["app"] == "library"
	assert created[1]["resources"] == resources
	assert created[1]["draft_blocks"] == [{"componentName": "div"}]
	assert "data-theme" in created[1]["script"]


def test_resource_collision_is_rejected_before_any_insert(monkeypatch):
	insert = Mock()
	def exists(doctype, name=None):
		if doctype == "DocType":
			return name in {"Studio App", "Studio Page", "Studio Page Resource"}
		return doctype == "Studio Page Resource" and name == "collision"

	db = SimpleNamespace(exists=exists)
	monkeypatch.setattr(
		drafts,
		"frappe",
		SimpleNamespace(db=db, has_permission=lambda *args, **kwargs: True, get_doc=insert),
	)
	monkeypatch.setattr(drafts, "validate_plan", lambda value: {"version": 2, "app": {"slug": "library", "title": "Library"}})
	monkeypatch.setattr(
		drafts,
		"_compile_draft_pages",
		lambda review: [{"blocks": [], "resources": [{"name": "collision"}]}],
	)

	with pytest.raises(ContractError, match="data source ID is already in use"):
		drafts.create_draft({})
	insert.assert_not_called()


@pytest.mark.parametrize("deadline", [None, "1700", 1700.0, True])
def test_confirmation_requires_the_reviewed_deadline_as_an_integer(deadline):
	with pytest.raises(ContractError, match="deadline is missing"):
		api._reviewed_deadline({"reviewed_expires_at": deadline})
	assert api._reviewed_deadline({"reviewed_expires_at": 1700}) == 1700


@pytest.mark.parametrize(
	("kind", "phrase"),
	[
		("studio_app_draft_create", "Studio app drafts are not enabled on this site"),
		("app_blueprint_create", "App blueprint creation is not enabled on this site"),
	],
)
def test_policy_error_names_the_disabled_action(monkeypatch, kind, phrase):
	from huf.ai.deskai.app_builder import api as builder

	settings = SimpleNamespace(cutover_status="Suppression Verified", policy_generation=1)
	monkeypatch.setattr(builder.frappe.db, "get_value", lambda *a, **k: None)
	monkeypatch.setattr(builder.frappe, "get_doc", lambda *a, **k: settings)
	monkeypatch.setattr(builder, "_settings_payload", lambda s: {"enabled": True, "allowed_actions": []})
	with pytest.raises(frappe.PermissionError) as raised:
		builder._require_policy(kind)
	message = str(raised.value)
	assert phrase in message and "Huf DeskAI Settings" in message
	assert "blueprint creation is disabled" not in message or kind == "app_blueprint_create"
