"""Telemetry sink used by service-level decision calls."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace


from huf.ai.decision.persistence import make_frappe_telemetry_sink
from huf.ai.decision.ops.throughput import mark_deployment_cooldown
from huf.ai.decision.telemetry import DecisionCall
from huf.ai.decision.types import DecisionOrigin, DecisionStatus


def _capturing_sink(
	*, origin: DecisionOrigin, mode: str, policy_name: str | None, box: list[str | None]
) -> Callable[[DecisionCall], None]:
	"""Wrap ``make_frappe_telemetry_sink()`` to fill in ``mode``/``origin``/``policy``, and
	capture the inserted docname.

	Two things ``DecisionRuntime._emit`` cannot fill in on its own, because it only sees the
	provider-neutral ``DecisionRequest``/``DecisionResponse``, not this module's caller-facing
	arguments:

	- ``mode`` / ``origin``: service-level concepts; changing ``DecisionRuntime``'s
	  constructor to know about them is out of this task's file scope, so the sink is wrapped
	  here instead.
	- ``policy_id`` -> ``Decision Call.policy``: ``make_decision_call`` sets
	  ``DecisionCall.policy_id`` from ``request.policy.policy_id``, the *semantic* id inside
	  a policy's ``definition_json`` (author-chosen, e.g. ``"support_urgency"``) -- not the
	  ``Decision Policy`` docname (autoname is ``field:policy_name``, e.g. ``"Escalate to
	  human_a1b2c3d4"``). ``persistence.py`` writes that value straight into ``policy``, a
	  Link to ``Decision Policy``; unless the two happen to coincide, ``doc.insert()`` fails
	  Frappe's Link-target validation on the very first named-policy call. This overrides
	  ``policy_id`` with the resolved policy's real docname (``None`` for an ad-hoc
	  definition, which has no ``Decision Policy`` row -- the Link stays blank, which is
	  valid; the semantic id and the fingerprint are still on ``policy_fingerprint``).

	Every ``DecisionCall`` the runtime emits (one per deployment attempt, plus one more if
	``apply_policy_fallback`` runs) is replaced with a copy carrying these overrides before it
	reaches the real Frappe sink. ``box[0]`` ends up holding the *last* row written, which is
	exactly the one ``ServiceResult.decision_call`` should point to (the fallback-wrapped row
	on failure, or the successful attempt's row).
	"""
	base_persist = make_frappe_telemetry_sink()

	def sink(call: DecisionCall) -> None:
		enriched = replace(
			call,
			policy_id=policy_name,
			mode=mode,
			origin_type=origin.origin_type,
			agent=origin.agent,
			agent_run=origin.agent_run,
			conversation=origin.conversation,
			flow_run=origin.flow_run,
			flow_node_id=origin.flow_node_id,
			automation=origin.automation,
			owner_user=origin.owner_user,
			shadow_of=origin.shadow_of,
			resolved_deployment=call.resolved_identity.deployment,
			resolved_provider=call.resolved_identity.provider,
		)

		# Mark deployment as degraded (60s cool-down) on RATE_LIMITED (429) response (T2A.11).
		if call.status == DecisionStatus.RATE_LIMITED.value and call.resolved_identity.deployment:
			mark_deployment_cooldown(deployment_name=call.resolved_identity.deployment)

		box[0] = base_persist(enriched)

	return sink
