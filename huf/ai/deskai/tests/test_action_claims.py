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
		renewed_at=None,
	)
	frappe = SimpleNamespace(
		session=SimpleNamespace(user="user@example.test"),
		local=SimpleNamespace(site="huf.example.test"),
		db=SimpleNamespace(sql=MagicMock(return_value=[record])),
		get_doc=MagicMock(),
		utils=SimpleNamespace(now=lambda: "2026-12-08 00:00:00"),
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


def test_delayed_old_confirmation_cannot_claim_the_renewed_window(setup_frappe):
	frappe, record = setup_frappe
	with pytest.raises(ContractError, match="expired"):
		claims.claim_approval("opaque" * 8, action(), policy_generation=3, now=2001, expected_expires_at=2000)
	record.expires_at = 2300  # renewal has updated the locked approval row
	with pytest.raises(ContractError, match="review has expired"):
		claims.claim_approval("opaque" * 8, action(), policy_generation=3, now=2200, expected_expires_at=2000)
	claims.claim_approval("opaque" * 8, action(), policy_generation=3, now=2200, expected_expires_at=2300)
	assert "for update" in frappe.db.sql.call_args_list[-2].args[0].lower()


def test_confirmation_that_wins_the_lock_prevents_renewal(setup_frappe):
	_, record = setup_frappe
	claims.claim_approval("opaque" * 8, action(), policy_generation=3, now=1999, expected_expires_at=2000)
	record.status = "Claimed"  # renewal's SELECT observes the committed claim
	with pytest.raises(ContractError, match="already been claimed"):
		claims.renew_approval("opaque" * 8, action(), policy_generation=4, now=2000, expected_expires_at=2000)


def test_claim_rejects_legacy_blueprint_confirmation_without_reviewed_deadline(setup_frappe):
	with pytest.raises(ContractError, match="expired"):
		claims.claim_approval("opaque" * 8, action(), policy_generation=3, now=1999, expected_expires_at=0)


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


def _outcome_frappe(frappe):
	frappe.db.savepoint = MagicMock()
	frappe.db.rollback = MagicMock()
	frappe.db.commit = MagicMock()
	frappe.utils = SimpleNamespace(now=lambda: "2026-12-07 10:00:00")
	return frappe


def test_recorded_outcome_marks_applied_in_the_callers_transaction(setup_frappe):
	frappe = _outcome_frappe(setup_frappe[0])
	frappe.db.sql.reset_mock()
	with claims.recorded_outcome("id1"):
		pass
	query, params = frappe.db.sql.call_args.args
	assert "applied_on" in query and "status='Claimed'" in query
	assert params[0] == "Applied" and params[3] == "id1" and params[2] is None
	frappe.db.commit.assert_not_called()


def test_recorded_outcome_failure_rolls_back_apply_consumes_and_commits_code_only(setup_frappe):
	frappe = _outcome_frappe(setup_frappe[0])
	frappe.db.sql.reset_mock()
	with pytest.raises(ValueError, match="secret detail"), claims.recorded_outcome("id1"):
		raise ValueError("secret detail")  # noqa: TRY003
	frappe.db.rollback.assert_called_once_with(save_point="deskai_apply")
	query, params = frappe.db.sql.call_args.args
	assert "failed_on" in query
	assert params[0] == "Failed" and params[2] == "ValueError" and "secret" not in str(params)
	frappe.db.commit.assert_called_once()


def test_recorded_outcome_failure_after_midflight_commit_falls_back_to_full_rollback(setup_frappe):
	frappe = _outcome_frappe(setup_frappe[0])
	frappe.db.rollback = MagicMock(side_effect=[RuntimeError("no savepoint"), None])
	with pytest.raises(ContractError), claims.recorded_outcome("id1"):
		raise ContractError("x")
	assert frappe.db.rollback.call_count == 2 and frappe.db.commit.call_count == 1


def test_replay_after_applied_or_failed_is_refused(setup_frappe):
	_, record = setup_frappe
	for status in ("Applied", "Failed"):
		record.status = status
		with pytest.raises(ContractError, match="already been claimed"):
			claims.claim_approval("opaque" * 8, action(), policy_generation=3, now=1000)
	record.status = "Expired"
	with pytest.raises(ContractError, match="expired"):
		claims.claim_approval("opaque" * 8, action(), policy_generation=3, now=1000)


def test_expire_pending_sweeps_only_pending_past_expiry(setup_frappe):
	frappe = _outcome_frappe(setup_frappe[0])
	frappe.db.sql.reset_mock()
	claims.expire_pending(now=5000)
	query, params = frappe.db.sql.call_args.args
	assert "status='Expired'" in query and "where status='Pending' and expires_at <= %s" in query
	assert params[1] == 5000


def test_renewal_rebinds_same_action_once_with_current_policy_and_fake_clock(setup_frappe):
	frappe, record = setup_frappe
	record.expires_at = 2000
	record.status = "Expired"
	expires_at = claims.renew_approval("opaque" * 8, action(), policy_generation=4, now=2000, expected_expires_at=2000)
	assert expires_at == 2300
	select, update = frappe.db.sql.call_args_list
	assert "for update" in select.args[0].lower()
	query, params = update.args
	assert "set status='Pending', policy_generation=%s" in query
	assert params == (4, 2300, "2026-12-08 00:00:00", "2026-12-08 00:00:00", "opaque" * 8)


@pytest.mark.parametrize(
	"changes,actor,site,generation,message",
	[
		(
			{"args": {"status": "Closed"}},
			"user@example.test",
			"huf.example.test",
			4,
			"binding does not match",
		),
		({}, "other@example.test", "huf.example.test", 4, "binding does not match"),
		({}, "user@example.test", "other.example.test", 4, "binding does not match"),
		({}, "user@example.test", "huf.example.test", -1, "non-negative"),
	],
)
def test_renewal_refuses_changed_binding_or_invalid_policy(
	setup_frappe, changes, actor, site, generation, message
):
	frappe, record = setup_frappe
	record.expires_at = 2000
	frappe.session.user, frappe.local.site = actor, site
	with pytest.raises(ContractError, match=message):
		claims.renew_approval("opaque" * 8, action(**changes), policy_generation=generation, now=2000)


def test_renewal_refuses_replay_and_nonexpired_approval(setup_frappe):
	frappe, record = setup_frappe
	with pytest.raises(ContractError, match="not expired"):
		claims.renew_approval("opaque" * 8, action(), policy_generation=3, now=1999)
	record.expires_at = 2000
	record.renewed_at = "2026-12-08 00:00:00"
	with pytest.raises(ContractError, match="already been claimed"):
		claims.renew_approval("opaque" * 8, action(), policy_generation=3, now=2000)


def test_old_renewal_review_cannot_renew_again(setup_frappe):
	_, record = setup_frappe
	record.expires_at = 2300
	with pytest.raises(ContractError, match="stale"):
		claims.renew_approval("opaque" * 8, action(), policy_generation=4, now=3000, expected_expires_at=2000)


def test_reviewed_renewal_recovers_unclaimed_legacy_row_without_deadline(setup_frappe):
	_, record = setup_frappe
	record.expires_at = None
	record.status = "Expired"
	expires_at = claims.renew_approval("opaque" * 8, action(), policy_generation=4, now=2000, expected_expires_at=2000)
	assert expires_at == 2300


def test_mark_unverified_only_downgrades_a_durable_applied_row_and_never_fails_it(setup_frappe):
	frappe, _ = setup_frappe
	claims.mark_unverified("id1", "build_or_verify_failed")
	sql, params = frappe.db.sql.call_args.args
	assert "set status='Applied (unverified)'" in sql
	assert "status='Applied'" in sql.split("where")[1]
	assert "Failed" not in sql
	assert params == ("build_or_verify_failed", "id1")


def test_claim_checks_expiry_after_waiting_for_row_lock(setup_frappe, monkeypatch):
	frappe, record = setup_frappe
	clock = SimpleNamespace(now=1999)

	def read_after_lock(*args, **kwargs):
		clock.now = 2000
		return [record]

	monkeypatch.setattr(claims.time, "time", lambda: clock.now)
	frappe.db.sql.side_effect = read_after_lock

	with pytest.raises(ContractError, match="expired"):
		claims.claim_approval("opaque" * 8, action(), policy_generation=3, expected_expires_at=2000)

	frappe.db.sql.assert_called_once()
