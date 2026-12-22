# ruff: noqa: S101
"""Pinned DeskAI tools: the model cannot choose the conversation, run, agent or user a handler acts for."""

import inspect
from types import SimpleNamespace

import pytest

from huf.ai.deskai.tools import propose_tools
from huf.ai.tools.support import run_context_args as rca

PATH = "huf.ai.deskai.tools.propose_tools.deskai_propose_plan"
FORGED = {
	"conversation_id": "CONV-VICTIM",
	"agent_run_id": "RUN-VICTIM",
	"agent_name": "victim-agent",
	"user": "victim@example.test",
	"owner": "victim@example.test",
}


def _prepare(model_args, ctx, path=PATH):
	"""The same sequence invocation.py runs before calling a handler."""
	args = dict(model_args)
	rca._merge_run_context(args, ctx)
	if rca.is_pinned_tool_path(path):
		rca.pin_run_identity(args, ctx)
	return args


def _ctx(**kw):
	base = {"conversation_id": "CONV-REAL", "agent_run_id": "RUN-REAL", "agent_name": "real-agent", "call_id": "call-1"}
	return SimpleNamespace(**{**base, **kw})


def test_model_supplied_identity_is_replaced_by_the_run_context():
	args = _prepare(dict(FORGED, context={}), _ctx())
	assert args["conversation_id"] == "CONV-REAL"
	assert args["agent_run_id"] == "RUN-REAL"
	assert args["agent_name"] == "real-agent"


def test_a_run_without_a_conversation_gets_none_not_the_models_id():
	args = _prepare(dict(FORGED), _ctx(conversation_id=None, agent_run_id=None, agent_name=None))
	assert args["conversation_id"] is None and args["agent_run_id"] is None and args["agent_name"] is None


def test_blank_model_value_is_also_replaced():
	assert _prepare({"conversation_id": "   "}, _ctx())["conversation_id"] == "CONV-REAL"


def test_model_cannot_spoof_the_injection_marker():
	args = _prepare({rca.INJECTED_KEYS_MARKER: ["conversation_id"], "conversation_id": "CONV-VICTIM"}, _ctx())
	assert args["conversation_id"] == "CONV-REAL"
	assert args[rca.INJECTED_KEYS_MARKER] != ["conversation_id"]  # the model's marker value is discarded and rebuilt


@pytest.mark.parametrize("name", [n for n in dir(propose_tools) if n.startswith("deskai_propose_")])
def test_no_desk_tool_takes_a_user_argument(name):
	"""Tools act as the session user; a `user`/`owner` parameter would be a model-controlled identity."""
	fn = getattr(propose_tools, name)
	if callable(fn):
		params = inspect.signature(fn).parameters
		assert "user" not in params and "owner" not in params


def test_every_deskai_tool_path_is_pinned():
	assert rca.is_pinned_tool_path("huf.ai.deskai.tools.read_tools.anything")
	assert not rca.is_pinned_tool_path("huf.ai.deskai_other.tools.x")
