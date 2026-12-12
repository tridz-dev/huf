"""Shadow dispatch and the background shadow job for service-level decision calls."""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import asdict
from typing import Any

import frappe

from huf.ai.decision.types import CandidateSource, DecisionOrigin, DecisionPolicy, Option, ServiceResult
from huf.ai.decision.service import MODE_SHADOW, is_runtime_enabled, SHADOW_ENQUEUED, _ResolvedPolicy, _execute_inline, _resolve_policy


# -- Shadow dispatch (T2A.10 wiring; T2A.11 implements run_shadow_job) --------------------


def _enqueue_shadow(
	*,
	resolved: _ResolvedPolicy,
	state: Any,
	candidates: Sequence[Option],
	candidate_source: CandidateSource | None,
	candidate_resolver_id: str | None,
	surface: str,
	origin: DecisionOrigin,
	pinned_deployment: str | None,
) -> ServiceResult:
	"""PLAN.md §4.7 step 3: serialize the request and enqueue, returning immediately.

	``huf.ai.decision.service.run_shadow_job`` (the target below) is T2A.11's function, not
	defined in this module -- ``frappe.enqueue`` resolves the string only when a worker
	dequeues the job, so referencing it ahead of that task landing is safe (nothing here
	calls or imports it). T2A.11 also owns the Shadow rate cap
	(``Agent Settings.decision_shadow_rate_per_minute``) and the per-deployment enforce
	throughput bucket (``throughput.py``); this function only does the unconditional
	dispatch PLAN.md §4.7 step 3 describes as part of ``run_policy`` itself. When T2A.11
	adds the rate cap, it drops/counts *before* this enqueue (or wraps this function) rather
	than after -- enqueuing and then dropping would already have paid the enqueue cost this
	step exists to avoid.

	T2A.11: Check the site's shadow rate cap before enqueuing. Drop and count if exceeded.
	"""
	# Check shadow rate cap from Agent Settings.decision_shadow_rate_per_minute (T2A.11).
	shadow_rate_per_minute = frappe.db.get_single_value(
		"Agent Settings", "decision_shadow_rate_per_minute"
	) or 0
	if shadow_rate_per_minute > 0 and not _check_shadow_rate_cap(shadow_rate_per_minute):
		# Rate cap exceeded; drop the call and count it.
		_increment_shadow_drop_counter()
		return ServiceResult(status=SHADOW_ENQUEUED)

	payload: dict[str, Any] = {
		"policy": resolved.policy_name,
		"policy_version": resolved.policy_version_name,
		"definition": None if resolved.policy_name else _policy_definition(resolved.policy),
		"decision_model": resolved.decision_model,
		"state": state,
		"candidates": [{"id": item.id, "description": item.description} for item in candidates],
		"candidate_source": candidate_source.value if candidate_source is not None else None,
		"candidate_resolver_id": candidate_resolver_id,
		"surface": surface,
		"origin": asdict(origin),
		"pinned_deployment": pinned_deployment,
	}
	frappe.enqueue(
		"huf.ai.decision.service.run_shadow_job",
		queue="short",
		enqueue_after_commit=True,
		is_async=True,
		**payload,
	)
	return ServiceResult(status=SHADOW_ENQUEUED)


def _policy_definition(policy: DecisionPolicy) -> dict[str, Any]:
	"""Re-serialize a resolved ad-hoc :class:`DecisionPolicy` back to the JSON shape
	:func:`~huf.ai.decision.policy.validate_policy_data` accepts, so an ad-hoc Shadow call
	can be reconstructed from the enqueued payload without re-sending raw Option objects.
	"""
	return {
		"policy_id": policy.policy_id,
		"version": policy.version,
		"minimum_confidence": policy.minimum_confidence,
		"fallback_action": policy.fallback_action,
		"store_state": policy.store_state,
		"max_state_bytes": policy.max_state_bytes,
		"required_modalities": sorted(policy.required_modalities),
		"state_bindings": [{"name": item.name, "path": item.path} for item in policy.state_bindings],
		"questions": [
			{
				"id": question.id,
				"kind": question.kind.value,
				"instructions": question.instructions,
				"options": [{"id": option.id, "description": option.description} for option in question.options],
				"allow_none": question.allow_none,
				"positive_criteria": question.positive_criteria,
				"negative_criteria": question.negative_criteria,
			}
			for question in policy.questions
		],
	}

# -- Shadow job and rate capping (T2A.11) -----------------------------------------------


def run_shadow_job(
	*,
	policy: str | None = None,
	policy_version: str | None = None,
	definition: dict[str, Any] | None = None,
	decision_model: str | None = None,
	state: Any = None,
	candidates: Sequence[dict[str, str]] = (),
	candidate_source: str | None = None,
	candidate_resolver_id: str | None = None,
	surface: str | None = None,
	origin: dict[str, Any] | None = None,
	pinned_deployment: str | None = None,
) -> None:
	"""Execute a shadow decision call enqueued by ``run_policy(mode="Shadow")``.

	This job is fired asynchronously by ``frappe.enqueue`` from ``_enqueue_shadow``, which
	already serialized the decision request (policy, state, candidates) into job arguments
	(PLAN.md §4.7 step 3 / D6). This function deserializes them, calls the shared
	``_execute_inline`` core with ``deadline=None`` (no wall-clock budget beyond provider
	timeouts, PLAN.md §4.7 step 3), and persists the result with ``shadow_of`` set to the
	production outcome reference (T2A.11).

	Args:
		All args come from ``_enqueue_shadow``'s payload: policy name or ad-hoc definition,
		decision model, state, candidates as serialized dicts, surface, origin as dict, etc.
	"""
	# Jobs queued before the kill switch was turned Off must not reach a provider.
	if not is_runtime_enabled():
		frappe.logger("huf").debug("Decision Runtime is Off; skipping queued shadow job")
		return

	# Deserialize origin back into a DecisionOrigin dataclass.
	origin_dict = origin or {}
	origin_obj = DecisionOrigin(
		origin_type=origin_dict.get("origin_type", "Playground"),
		agent=origin_dict.get("agent"),
		agent_run=origin_dict.get("agent_run"),
		conversation=origin_dict.get("conversation"),
		flow_run=origin_dict.get("flow_run"),
		flow_node_id=origin_dict.get("flow_node_id"),
		automation=origin_dict.get("automation"),
		owner_user=origin_dict.get("owner_user"),
		shadow_of=origin_dict.get("shadow_of"),
	)

	# Deserialize candidates back into Option objects.
	candidate_objects = [Option(id=item["id"], description=item.get("description", "")) for item in candidates]

	# Deserialize candidate_source back into CandidateSource enum if present.
	candidate_source_enum = None
	if candidate_source:
		try:
			candidate_source_enum = CandidateSource(candidate_source)
		except (ValueError, KeyError):
			pass

	# Call the shared inline execution core with no deadline (T2A.11 / PLAN.md §4.7 step 3).
	_execute_inline(
		resolved=_resolve_policy(
			policy=policy,
			definition=definition,
			decision_model=decision_model,
			policy_version=policy_version,
		),
		state=state,
		candidates=candidate_objects,
		candidate_source=candidate_source_enum,
		candidate_resolver_id=candidate_resolver_id,
		surface=surface or "Playground",
		mode=MODE_SHADOW,
		origin=origin_obj,
		pinned_deployment=pinned_deployment,
		deadline=None,
	)


def _check_shadow_rate_cap(shadow_rate_per_minute: int) -> bool:
	"""Check if a shadow call fits within the site's per-minute rate cap.

	Uses a Redis-backed sliding-window counter stored in ``frappe.cache()``. Returns
	``True`` if a call may proceed (a token was consumed from the bucket); ``False`` if
	the cap is exhausted and this call should be dropped.

	Args:
		shadow_rate_per_minute: The configured limit from ``Agent Settings``.

	Returns:
		``True`` if the call may proceed; ``False`` if dropped.
	"""
	if shadow_rate_per_minute <= 0:
		return True  # No limit; all calls proceed.

	cache_key = "huf_decision_shadow_rate_limit"
	window_key = f"{cache_key}:window"
	cache = frappe.cache()

	try:
		current = cache.get_value(cache_key)
		window_str = cache.get_value(window_key)
	except Exception:
		# Cache read failure: fail open.
		return True

	now = time.time()
	window_start = float(window_str) if window_str else now

	# Reset the bucket every minute.
	if now - window_start >= 60:
		try:
			cache.set_value(cache_key, shadow_rate_per_minute - 1, expires_in_sec=60)
			cache.set_value(window_key, str(now), expires_in_sec=60)
		except Exception:
			# Cache write failure: fail open.
			pass
		return True

	# Within the current minute window: check and decrement the count.
	current_int = int(current) if current else shadow_rate_per_minute
	if current_int <= 0:
		# Cap exhausted.
		return False

	# Consume one token.
	try:
		cache.set_value(cache_key, current_int - 1, expires_in_sec=60)
	except Exception:
		# Cache write failure: fail open.
		pass

	return True


def _increment_shadow_drop_counter() -> None:
	"""Increment the counter of shadow calls dropped due to rate capping.

	Best-effort: failures are logged but do not raise.
	"""
	try:
		cache_key = "huf_decision_shadow_dropped_count"
		cache = frappe.cache()
		current = int(cache.get_value(cache_key) or 0)
		cache.set_value(cache_key, current + 1, expires_in_sec=3600)  # Keep for 1 hour.
	except Exception as exc:
		frappe.logger("huf").debug(f"Failed to increment shadow drop counter: {exc!s}")
