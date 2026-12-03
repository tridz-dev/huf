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


def build_decide_tool(agent_doc: Any, conversation_id: str | None = None):
	"""Return the ``decide`` tool for ``agent_doc``, or None when it must not be exposed."""
	if not decide_tool_enabled(agent_doc):
		return None

	bound_policies = tuple(sorted(get_agent_tool_bindings(agent_doc).keys()))
	# Restrict the JSON schema to the bound policy names (not just documented in prose)
	# so the model cannot name a policy that was never bound (D9).
	PolicyName = Literal[bound_policies]
	origin = DecisionOrigin(
		origin_type="Agent Run",
		agent=agent_doc.name,
		conversation=conversation_id,
		owner_user=getattr(frappe.session, "user", None),
	)

	@function_tool
	def decide(policy: PolicyName, state: str, candidates: str | None = None) -> str:
		parsed_candidates = None
		if candidates:
			try:
				parsed_candidates = json.loads(candidates)
			except (TypeError, ValueError):
				return json.dumps(
					{
						"status": "error",
						"answer": None,
						"confidence": None,
						"error": "candidates must be a JSON array of {id, description} objects",
					}
				)
		result = run_decide(
			agent_doc,
			policy=policy,
			state=state,
			candidates=parsed_candidates,
			origin=origin,
		)
		return json.dumps(result)

	decide.description = _DECIDE_DOC
	return decide
