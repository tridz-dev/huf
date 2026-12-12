"""Agent decision binding resolution: modes, priority, malformed rows, build_surface_state."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from huf.ai.decision.agent_surfaces import build_surface_state
from huf.ai.decision.binding import ADVISE_SURFACES, resolve_agent_decision_binding


def row(**kw):
	base = {"surface": "Tool Selection", "policy": "p", "mode": "Enforce", "enabled": True, "priority": 100}
	base.update(kw)
	return SimpleNamespace(**base)


def agent(*rows):
	return SimpleNamespace(decision_bindings=list(rows))


def test_no_bindings_attribute_or_empty_resolves_none():
	assert resolve_agent_decision_binding(SimpleNamespace(), "Tool Selection") is None
	assert resolve_agent_decision_binding(agent(), "Tool Selection") is None
	assert resolve_agent_decision_binding(SimpleNamespace(decision_bindings=None), "Tool Selection") is None


@pytest.mark.parametrize("bad", [row(mode="Off"), row(mode=None), row(mode=""), row(enabled=False), row(policy=None), row(policy="  "), row(policy=7), row(surface="Other")])
def test_unusable_rows_are_skipped(bad):
	assert resolve_agent_decision_binding(agent(bad), "Tool Selection") is None


def test_lowest_priority_number_wins_and_ties_break_by_policy_name():
	out = resolve_agent_decision_binding(agent(row(policy="b", priority=5), row(policy="a", priority=5), row(policy="z", priority=1)), "Tool Selection")
	assert out.policy == "z"
	out = resolve_agent_decision_binding(agent(row(policy="b", priority=5), row(policy="a", priority=5)), "Tool Selection")
	assert out.policy == "a"


def test_negative_priority_is_clamped_to_zero():
	assert resolve_agent_decision_binding(agent(row(priority=-9)), "Tool Selection").priority == 0


def test_requested_mode_filters():
	a = agent(row(policy="s", mode="Shadow"), row(policy="e", mode="Enforce"))
	assert resolve_agent_decision_binding(a, "Tool Selection", requested_mode="Shadow").policy == "s"
	assert resolve_agent_decision_binding(a, "Tool Selection", requested_mode="Advise") is None


def test_advise_only_where_surface_supports_it():
	unsupported = next(s for s in ("Tool Selection", "Skill Selection", "Agent Tool") if s not in ADVISE_SURFACES)
	assert resolve_agent_decision_binding(agent(row(surface=unsupported, mode="Advise")), unsupported) is None
	if ADVISE_SURFACES:
		ok = sorted(ADVISE_SURFACES)[0]
		assert resolve_agent_decision_binding(agent(row(surface=ok, mode="Advise")), ok).mode == "Advise"


def test_surface_state_is_pure_and_tolerates_empty_kwargs():
	kwargs = {"request_text": "hello", "agent_name": "A"}
	snapshot = dict(kwargs)
	out = build_surface_state(kwargs)
	assert kwargs == snapshot and isinstance(out, dict)
	assert isinstance(build_surface_state({}), dict)
