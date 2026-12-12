"""Model-facing ``decide`` function tool (D9, Agent Tool surface, PLAN.md section 3.6).

Registered only when the Agent has an enabled Agent Tool binding AND the site kill switch
(``Agent Settings.decision_runtime_enabled``) is on, so an agent without either gets no
``decide`` tool and pays no cost for it.
"""

from __future__ import annotations

import json
from typing import Any, Literal

import frappe
from agents import function_tool

from huf.ai.decision.decide_tool import decide_tool_enabled, get_agent_tool_bindings, run_decide
from huf.ai.decision.types import DecisionOrigin

_DECIDE_DOC = (
	"Ask a bound Decision Policy an advisory question. Never grants "
	"permission and has no side effects -- use your own judgement about "
	"the result. state is the text describing what you want a decision "
	"about. candidates is an optional JSON array string of "
	'{"id": str, "description": str} objects; required only for '
	"policies that ask you to choose among options, ignored otherwise."
)


def _make_origin(agent_doc: Any, conversation_id: str | None, agent_run_id: str | None) -> DecisionOrigin:
	"""Origin for one tool call, so the Decision Call links to its Agent Run and conversation.

	The run id is resolved at call time: the tool is built before the Agent Run row exists on
	some paths, so the build-time id may be empty while the run flag is set by call time.
	"""
	try:
		run = agent_run_id or getattr(frappe.flags, "huf_current_agent_run_id", None)
		user = getattr(frappe.session, "user", None)
	except RuntimeError:  # no bound site (unit tests): fall back to what was passed in
		run, user = agent_run_id, None
	return DecisionOrigin(
		origin_type="Agent Run",
		agent=agent_doc.name,
		agent_run=run,
		conversation=conversation_id,
		owner_user=user,
	)


def _parse_candidates(candidates: str | None):
	"""Return ``(parsed, error_json)``; exactly one of the two is meaningful."""
	if not candidates:
		return None, None
	try:
		return json.loads(candidates), None
	except (TypeError, ValueError):
		return None, json.dumps(
			{
				"status": "error",
				"answer": None,
				"confidence": None,
				"error": "candidates must be a JSON array of {id, description} objects",
			}
		)


def _dumps(result: dict) -> str:
	"""Strict-JSON result for the model: NaN/Decimal/datetime values are sanitised, never emitted raw."""
	from huf.ai.decision.api.read import jsonable

	return json.dumps(jsonable(result), allow_nan=False)


def tool_slug(policy: str) -> str:
	"""Stable tool-name suffix for a policy: ``decide_<slug>`` (lowercase, a-z0-9_)."""
	import re

	return "decide_" + (re.sub(r"[^a-z0-9]+", "_", policy.lower()).strip("_") or "policy")


def build_policy_tools(agent_doc: Any, conversation_id: str | None = None, agent_run_id: str | None = None) -> list:
	"""One auto-exposed tool per Agent Tool binding that sets ``expose_as_tool``.

	Same gate, binding rules and recording as the generic ``decide`` tool, but the model
	gets a purpose-named tool (``decide_<policy>``) with no policy argument to choose.
	"""
	if not decide_tool_enabled(agent_doc):
		return []
	exposed = {
		getattr(row, "policy", None)
		for row in getattr(agent_doc, "decision_bindings", None) or ()
		if getattr(row, "surface", None) == "Agent Tool" and getattr(row, "expose_as_tool", 0)
	}
	tools = []
	for policy in sorted(set(get_agent_tool_bindings(agent_doc)) & exposed):
		tools.append(_build_single_policy_tool(agent_doc, policy, conversation_id, agent_run_id))
	return tools


def _build_single_policy_tool(agent_doc: Any, policy: str, conversation_id: str | None, agent_run_id: str | None):
	name = tool_slug(policy)

	def _run(state: str, candidates: str | None = None) -> str:
		parsed, error = _parse_candidates(candidates)
		if error:
			return error
		return _dumps(
			run_decide(
				agent_doc,
				policy=policy,
				state=state,
				candidates=parsed,
				origin=_make_origin(agent_doc, conversation_id, agent_run_id),
			)
		)

	_run.__name__ = name
	_run.__doc__ = f"Ask the {policy!r} Decision Policy. " + _DECIDE_DOC.split(". ", 1)[1]
	return function_tool(_run, name_override=name)


def build_decide_tool(agent_doc: Any, conversation_id: str | None = None, agent_run_id: str | None = None):
	"""Return the ``decide`` tool for ``agent_doc``, or None when it must not be exposed."""
	if not decide_tool_enabled(agent_doc):
		return None

	bound_policies = tuple(sorted(get_agent_tool_bindings(agent_doc).keys()))
	# Restrict the JSON schema to the bound policy names (not just documented in prose)
	# so the model cannot name a policy that was never bound (D9).
	PolicyName = Literal[bound_policies]

	@function_tool
	def decide(policy: PolicyName, state: str, candidates: str | None = None) -> str:
		parsed_candidates, error = _parse_candidates(candidates)
		if error:
			return error
		result = run_decide(
			agent_doc,
			policy=policy,
			state=state,
			candidates=parsed_candidates,
			origin=_make_origin(agent_doc, conversation_id, agent_run_id),
		)
		return _dumps(result)

	decide.description = _DECIDE_DOC
	return decide
