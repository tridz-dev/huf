"""Durable approval claims bind identity, action inputs, expiry and generation."""

# ruff: noqa: S101

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from huf.ai.deskai import action_claims as claims
from huf.ai.deskai.contracts import ContractError


def action(**changes):
	value = {
		"version": 1,
		"kind": "update_fields",
		"target": {"doctype": "Task", "docname": "TASK-1"},
		"args": {"status": "Open"},
		"context_id": "ctx-1",
		"expected_revision": "2026-12-01 12:00:00",
		"idempotency_key": "once-1",
	}
	value.update(changes)
	return value


@pytest.fixture
def setup_frappe(monkeypatch):
	record = SimpleNamespace(
		name="opaque" * 8,
		actor="user@example.test",
		site="huf.example.test",
		action_kind="update_fields",
		target_doctype="Task",
		target_name="TASK-1",
		context_id="ctx-1",
		expected_revision="2026-12-01 12:00:00",
		arguments_hash=claims.build_binding(
			action(), actor="user@example.test", site="huf.example.test", policy_generation=3, expires_at=2000
		).arguments_hash,
		idempotency_key="once-1",
		policy_generation=3,
		expires_at=2000,
		status="Pending",
	)
	frappe = SimpleNamespace(
		session=SimpleNamespace(user="user@example.test"),
		local=SimpleNamespace(site="huf.example.test"),
		db=SimpleNamespace(sql=MagicMock(return_value=[record])),
		get_doc=MagicMock(),
	)
	monkeypatch.setattr(claims, "frappe", frappe)
	return frappe, record


def test_issue_uses_server_identity_and_persists_opaque_pending_approval(setup_frappe, monkeypatch):
	frappe, _ = setup_frappe
	instance = SimpleNamespace(flags=SimpleNamespace(), insert=MagicMock())
	frappe.get_doc.return_value = instance
	monkeypatch.setattr(claims.secrets, "token_urlsafe", lambda _: "o" * 43)
	monkeypatch.setattr(claims.time, "time", lambda: 1000)
	result = claims.issue_approval(action(), policy_generation=3)
	assert result == "o" * 43
	doc_values = frappe.get_doc.call_args.args[0]
	assert doc_values["actor"] == "user@example.test" and doc_values["site"] == "huf.example.test"
	assert doc_values["expires_at"] == 1300 and doc_values["status"] == "Pending"
	instance.insert.assert_called_once_with(ignore_permissions=True, set_name=result)
	assert instance.flags.deskai_server_write is True


def test_claim_marks_pending_row_claimed_and_returns_binding(setup_frappe):
	frappe, _ = setup_frappe
	binding = claims.claim_approval("opaque" * 8, action(), policy_generation=3, now=1999)
	assert binding.actor == "user@example.test"
	statements = [call.args[0] for call in frappe.db.sql.call_args_list]
	assert "for update" in statements[0].lower()
	assert "where name=%s and status='Pending'" in statements[1]


@pytest.mark.parametrize(
	"changes,generation,now,message",
	[
		({}, 3, 2000, "expired"),
		({"args": {"status": "Closed"}}, 3, 1000, "does not match"),
		({"expected_revision": "2026-12-02 12:00:00"}, 3, 1000, "does not match"),
		({"target": {"doctype": "Task", "docname": "TASK-2"}}, 3, 1000, "does not match"),
		({}, 4, 1000, "does not match"),
	],
)
def test_claim_rejects_expired_changed_action_or_generation(setup_frappe, changes, generation, now, message):
	with pytest.raises(ContractError, match=message):
		claims.claim_approval("opaque" * 8, action(**changes), policy_generation=generation, now=now)


def test_claim_rejects_replay(setup_frappe):
	_, record = setup_frappe
	record.status = "Claimed"
	with pytest.raises(ContractError, match="already been claimed"):
		claims.claim_approval("opaque" * 8, action(), policy_generation=3, now=1000)
