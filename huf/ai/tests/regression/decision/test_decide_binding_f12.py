"""F12: state bindings whose path is not "$" (projection, missing paths, string state from the decide tool)."""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest

from huf.ai.decision import decide_tool, service
from huf.ai.decision.errors import DecisionError, DecisionErrorCode
from huf.ai.decision.state import _project_state, prepare_state
from huf.ai.decision.types import DecisionStatus, ServiceResult, StateBinding

from ._builders import policy, request, success
from .test_decide_tool_never_raises import FIXED, ORIGIN, agent


def bound(*bindings: StateBinding):
	return policy(state_bindings=tuple(bindings))


def test_non_dollar_binding_projects_nested_value():
	state = {"ticket": {"id": 7, "tags": ["a", "b"]}, "noise": "x"}
	out = _project_state(state, bound(StateBinding("tid", "ticket.id"), StateBinding("tag", "ticket.tags.1")))
	assert out == {"tid": 7, "tag": "b"}  # unbound `noise` is never projected


def test_dollar_binding_projects_whole_state():
	assert _project_state({"a": 1}, bound(StateBinding("all", "$"))) == {"all": {"a": 1}}


def test_falsy_values_are_projected_not_treated_as_missing():
	state = {"a": 0, "b": None, "c": "", "d": []}
	out = _project_state(state, bound(*(StateBinding(k, k) for k in state)))
	assert out == state


@pytest.mark.parametrize(
	"path,state",
	[("ticket.id", {}), ("ticket.id", {"ticket": {}}), ("ticket.id", {"ticket": 5}), ("tags.3", {"tags": ["a"]}),
	 ("tags.x", {"tags": ["a"]}), ("tags.-1", {"tags": ["a"]}), ("a.b", {"a": None}), ("a", "plain string")],
)
def test_missing_binding_is_policy_invalid_with_stable_message(path, state):
	with pytest.raises(DecisionError) as exc:
		_project_state(state, bound(StateBinding("v", path)))
	assert exc.value.code == DecisionErrorCode.POLICY_INVALID
	assert "required state binding is missing" in str(exc.value)


def test_missing_binding_message_does_not_echo_state():
	with pytest.raises(DecisionError) as exc:
		_project_state({"secret": "hunter2"}, bound(StateBinding("v", "nope.deep")))
	assert "hunter2" not in str(exc.value) and "nope" not in str(exc.value)


def test_prepare_state_applies_secret_redaction_after_projection():
	from huf.ai.decision.backends.fake import FakeDecisionBackend

	req = request(state={"user": {"api_key": "sk-1", "name": "n"}})
	pol = bound(StateBinding("u", "user"))
	prepared = prepare_state(req, pol, FakeDecisionBackend().capabilities())
	assert json.loads(prepared.canonical_json)["u"] == {"api_key": "[REDACTED]", "name": "n"}


def test_prepare_state_with_empty_bindings_is_policy_invalid():
	from huf.ai.decision.backends.fake import FakeDecisionBackend

	with pytest.raises(DecisionError) as exc:
		prepare_state(request(), bound(), FakeDecisionBackend().capabilities())
	assert exc.value.code == DecisionErrorCode.POLICY_INVALID


def test_f12_json_string_state_resolves_dotted_binding():
	"""The model supplies `state` as a JSON string; a dotted binding should see its fields."""
	state = json.dumps({"ticket": {"id": 7}})
	assert _project_state(state, bound(StateBinding("tid", "ticket.id"))) == {"tid": 7}


def test_f12_decide_tool_string_state_reaches_service_as_structured_state():
	seen = {}

	def _run_policy(**kwargs):
		seen.update(kwargs)
		return ServiceResult(status=DecisionStatus.SUCCESS, response=success())

	with patch.object(decide_tool, "_policy_shape", return_value=FIXED), patch.object(
		decide_tool, "_finish_trace", return_value={}
	), patch.object(service, "run_policy", _run_policy):
		decide_tool.run_decide(agent(), policy="triage", state='{"ticket": {"id": 7}}', candidates=None, origin=ORIGIN)
	assert isinstance(seen["state"], dict), "string state is forwarded verbatim and cannot satisfy dotted bindings"


def test_decide_tool_string_state_with_failed_projection_is_unavailable_and_leak_free():
	from huf.ai.decision.types import DecisionResponse

	failed = DecisionResponse(status=DecisionStatus.FAILED, error_code=DecisionErrorCode.POLICY_INVALID.value)
	with patch.object(decide_tool, "_policy_shape", return_value=FIXED), patch.object(
		decide_tool, "_finish_trace", return_value={}
	), patch.object(service, "run_policy", return_value=ServiceResult(status=DecisionStatus.FAILED, response=failed)):
		out = decide_tool.run_decide(agent(), policy="triage", state='{"ticket": 7}', candidates=None, origin=ORIGIN)
	assert out["status"] == "unavailable" and out["answer"] is None


@pytest.mark.parametrize("raw", ["ticket 7", "{", "7", '"str"'])
def test_decide_tool_plain_text_state_is_forwarded_raw_and_still_runs(raw):
	seen = {}

	def _run_policy(**kw):
		seen["state"] = kw["state"]
		from huf.ai.decision.types import DecisionResponse

		return ServiceResult(status=DecisionStatus.FAILED, response=DecisionResponse(status=DecisionStatus.FAILED, error_code=DecisionErrorCode.POLICY_INVALID.value))

	with patch.object(decide_tool, "_policy_shape", return_value=FIXED), patch.object(
		decide_tool, "_finish_trace", return_value={}
	), patch.object(service, "run_policy", _run_policy):
		out = decide_tool.run_decide(agent(), policy="triage", state=raw, candidates=None, origin=ORIGIN)
	assert seen["state"] == raw and out["answer"] is None
