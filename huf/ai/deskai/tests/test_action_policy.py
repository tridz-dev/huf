# ruff: noqa: S101

import pytest

from huf.ai.deskai.action_policy import (
	assert_binding_matches,
	build_binding,
	hash_arguments,
)
from huf.ai.deskai.contracts import ContractError


def _action(args=None):
	return {
		"version": 1,
		"kind": "update_fields",
		"target": {"doctype": "Task", "docname": "TASK-1"},
		"args": args or {"status": "Open"},
		"context_id": "ctx-1",
		"expected_revision": "2026-12-01 12:00:00",
		"idempotency_key": "once-1",
	}


def _binding(action=None, **overrides):
	values = {
		"actor": "user@example.test",
		"site": "huf.example.test",
		"policy_generation": 3,
		"expires_at": 2000,
	}
	values.update(overrides)
	return build_binding(action or _action(), **values)


def test_binding_captures_server_identity_revision_generation_and_args_hash():
	binding = _binding()
	assert binding.actor == "user@example.test"
	assert binding.site == "huf.example.test"
	assert binding.expected_revision == "2026-12-01 12:00:00"
	assert binding.policy_generation == 3
	assert binding.arguments_hash == hash_arguments({"status": "Open"})


@pytest.mark.parametrize(
	"overrides, message",
	[
		({"actor": "Guest"}, "authenticated identity"),
		({"site": " "}, "authenticated identity"),
		({"policy_generation": True}, "non-negative integer"),
		({"policy_generation": -1}, "non-negative integer"),
		({"expires_at": 0}, "positive integer"),
		({"expires_at": True}, "positive integer"),
	],
)
def test_binding_rejects_unresolved_identity_and_invalid_policy_metadata(overrides, message):
	with pytest.raises(ContractError, match=message):
		_binding(**overrides)


def test_browser_cannot_supply_actor_or_site_authority():
	with pytest.raises(ContractError, match="unrecognized fields"):
		_binding({**_action(), "actor": "attacker@example.test", "site": "other.test"})


def test_argument_hash_is_order_independent_and_rejects_non_json_values():
	assert hash_arguments({"a": 1, "b": {"x": True}}) == hash_arguments({"b": {"x": True}, "a": 1})
	with pytest.raises(ContractError, match="JSON values"):
		hash_arguments({"not_json": object()})


def test_binding_match_rejects_expiry_and_any_bound_change():
	approved = _binding()
	assert_binding_matches(approved, _binding(), now=1999)
	with pytest.raises(ContractError, match="expired"):
		assert_binding_matches(approved, _binding(), now=2000)
	with pytest.raises(ContractError, match="does not match"):
		assert_binding_matches(approved, _binding(policy_generation=4), now=1000)
	with pytest.raises(ContractError, match="does not match"):
		assert_binding_matches(approved, _binding(_action({"status": "Closed"})), now=1000)
