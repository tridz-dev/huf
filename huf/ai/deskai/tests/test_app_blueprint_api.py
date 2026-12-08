"""Regression checks for the app blueprint approval boundary."""

# ruff: noqa: S101, TRY003

from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import frappe
import pytest

from huf.ai.deskai.app_builder import api


@pytest.fixture
def boundary(monkeypatch):
	def throw(message, exception):
		raise exception(message)

	server = SimpleNamespace(
		session=SimpleNamespace(user="Administrator"),
		local=SimpleNamespace(site="example.test"),
		throw=throw,
		PermissionError=frappe.PermissionError,
		ValidationError=frappe.ValidationError,
	)
	monkeypatch.setattr(api, "frappe", server)
	monkeypatch.setattr(api, "_require_policy", lambda: 3)
	monkeypatch.setattr(api, "_review", lambda action: {**action["args"]["blueprint"], "reports": []})
	issue = Mock(return_value="approval")
	monkeypatch.setattr(api.action_claims, "issue_approval", issue)
	payload = {
		"version": 1,
		"context": {
			"version": 1,
			"context_id": "desk",
			"site": "example.test",
			"user": "Administrator",
			"route": "/app",
			"doctype": "Workspace",
			"docname": "Library Desk",
			"modified": "new",
		},
		"action": {
			"version": 1,
			"kind": api.ACTION_KIND,
			"target": {"doctype": "Workspace", "docname": "Library Desk"},
			"args": {"blueprint": {"title": "Library Desk"}},
			"context_id": "desk",
			"expected_revision": "new",
			"idempotency_key": "build-1",
		},
	}
	return server, payload, issue


def test_proposal_binds_normalized_blueprint(boundary):
	_, payload, issue = boundary
	result = api.propose_app_blueprint(payload)
	approved = issue.call_args.args[0]
	assert result["blueprint"] == approved["args"]["blueprint"] == {"title": "Library Desk", "reports": []}
	assert issue.call_args.kwargs == {"policy_generation": 3}


def test_review_refuses_impersonation_and_mismatched_target(boundary):
	server, payload, issue = boundary
	wrong = deepcopy(payload)
	wrong["action"]["target"]["docname"] = "Different Workspace"
	with pytest.raises(frappe.ValidationError, match="reviewed context"):
		api.propose_app_blueprint(wrong)
	server.session.user = "other@example.test"
	with pytest.raises(frappe.PermissionError, match="Administrator"):
		api.propose_app_blueprint(payload)
	issue.assert_not_called()
