"""replay_policy: rerun a stored Decision Call against another policy version."""

from __future__ import annotations

import json
from typing import Any

import frappe
from frappe import _

from huf.ai.decision import service
from huf.ai.decision.types import CandidateSource, DecisionOrigin, Option



def replay_policy(
	decision_call: str,
	target_policy_version: str,
	*,
	candidate_source: str | None = None,
	candidate_resolver_id: str | None = None,
	candidates: Any = None,
) -> dict:
	"""Rerun a stored Decision Call's request against a different (newer) published policy
	version, using ``service.run_policy`` -- the same entry point every production caller uses,
	so a replay is a real, gated run (kill switch, spend cap, throughput) against the exact
	machinery that would be used in production, not a separate simulation path.

	Not persisted as a normal production call: the replay's ``surface`` is set to
	``"Replay:<original surface>"`` and its ``origin_type`` to ``"Playground"`` with
	``owner_user`` set to the calling user (D17: no new auth scheme -- this is the same
	Playground-shaped Manual call ``api.run_decision`` already makes). This is the "persist with
	a clearly marked purpose" option from this task's brief rather than a silent no-persist mode:
	``service.run_policy`` (out of this task's file scope) has no flag to skip its telemetry
	sink, and skipping it here would mean a replay leaves no audit trail at all, including on
	failure. The marked ``surface`` value keeps a replay out of ``get_policy_metrics``/
	``get_shadow_agreement`` results for the real surface (those filter by the original surface
	name) and out of ``api.get_binding_stats`` (which filters by ``(agent, surface, policy)`` of
	a real binding) without needing a schema change.

	What a replay can and cannot reconstruct from the stored call:

	- **State**: ``Decision Call.state_snapshot`` is only populated when the original policy had
	  ``store_state=True`` (``persistence.py``). Without it there is nothing to replay against,
	  so this raises rather than silently running with ``state=None`` (a policy's questions are
	  answered *from* the state; running with none is not "the same request against a newer
	  version", it is a different request).
	- **Candidates**: ``Decision Call.candidate_ids_json`` stores ids only -- no descriptions
	  (``telemetry.make_decision_call`` never persists ``Option.description``). Reconstructed
	  candidates therefore have an empty ``description``, which can change a backend's answer for
	  policies whose questions read the description text. Pass ``candidates`` (a list of
	  ``{"id", "description"}``) to override with better data when available (e.g. a caller that
	  still has the original request in hand); otherwise this is a known, accepted precision
	  loss, not a bug.
	- **candidate_source**: not persisted on ``Decision Call`` at all (see ``types.DecisionRequest``
	  vs ``telemetry.DecisionCall`` -- the field exists on the request, not the stored call), so
	  it cannot be recovered from history. Required by the runtime only when the target version
	  has a ``select`` question (``runtime.py``: "if select_questions and candidate_source is
	  None"); pass it explicitly when replaying such a policy, else this raises whatever
	  ``run_policy``/the runtime raises for a missing provenance declaration -- this function
	  does not guess one.
	- **question_snapshot**: the DocType field exists but ``persistence.persist`` never writes
	  it, so there is nothing to compare the target version's questions against; a replay simply
	  runs the target version's own current question set, exactly as a fresh call to that version
	  would.

	Args:
		decision_call: The stored ``Decision Call`` docname to replay. Read access is enforced
			by ``doc.check_permission("read")`` -- the same D5 rule ``api.get_decision_call``
			uses.
		target_policy_version: ``Decision Policy Version`` docname to run against. Must belong
			to the same ``Decision Policy`` as the original call and be Published or Retired
			(the same rule ``service._resolve_policy`` applies to a pinned version).
		candidate_source: Override for the request's declared candidate provenance (a
			``CandidateSource`` value). See "candidate_source" above.
		candidate_resolver_id: Passed straight through to ``service.run_policy`` alongside
			``candidate_source`` -- required by the runtime whenever ``candidate_source`` is
			given and is not ``"policy_options"`` (``runtime._validate_request_candidates``).
		candidates: Override for the candidate/option list (JSON-decoded list of
			``{"id", "description"}`` mappings, or already-decoded). Defaults to the original
			call's ``candidate_ids_json`` with empty descriptions.

	Returns:
		``{original_decision_call, original_policy_version, target_policy_version,
		service_result, limitations}`` where ``service_result`` is the raw, un-serialized
		``huf.ai.decision.types.ServiceResult`` (``api.replay_policy`` pops and serializes it
		through the same ``_serialize_service_result`` helper ``run_decision`` uses, so raw
		backend metadata stays admin-gated in one place, and ``ServiceResult.decision_call`` is
		the replay's own persisted docname) and ``limitations`` restates the bullets above as
		short machine-readable strings for a UI to surface next to the result.

	Raises:
		frappe.DoesNotExistError: unknown ``decision_call`` or ``target_policy_version``.
		frappe.PermissionError: caller cannot read the original ``Decision Call`` (D5).
		frappe.ValidationError: no ``state_snapshot`` to replay, or ``target_policy_version``
			does not belong to the same policy as the original call, or is not
			Published/Retired.
		ValueError: propagated from ``service.run_policy`` for any other bad call shape (e.g. a
			missing ``candidate_source`` the target version's questions require).
	"""
	original = frappe.get_doc("Decision Call", decision_call)
	original.check_permission("read")

	if not original.policy:
		frappe.throw(
			_("Decision Call {0} has no Decision Policy (it was an ad-hoc/definition call) and cannot be replayed against a policy version.").format(decision_call),
			frappe.ValidationError,
		)

	version_doc = frappe.get_doc("Decision Policy Version", target_policy_version)
	if version_doc.policy != original.policy:
		frappe.throw(
			_("target_policy_version {0} belongs to policy {1}, not {2} (the original call's policy).").format(
				target_policy_version, version_doc.policy, original.policy
			),
			frappe.ValidationError,
		)
	if version_doc.status not in ("Published", "Retired"):
		frappe.throw(
			_("target_policy_version {0} must be Published or Retired to replay against.").format(target_policy_version),
			frappe.ValidationError,
		)

	if not original.state_snapshot:
		frappe.throw(
			_(
				"Decision Call {0} has no stored state_snapshot to replay -- its policy ran with "
				"store_state disabled at the time."
			).format(decision_call),
			frappe.ValidationError,
		)
	try:
		state = json.loads(original.state_snapshot)
	except (TypeError, ValueError):
		state = original.state_snapshot  # stored as plain text, not JSON -- pass through as-is

	limitations = [
		"state: replayed from state_snapshot (only available because store_state was enabled on the original run).",
	]

	if candidates is not None:
		decoded_candidates = json.loads(candidates) if isinstance(candidates, str) else candidates
		parsed_candidates = tuple(
			item if isinstance(item, Option) else Option(id=str(item["id"]), description=str(item.get("description", "")))
			for item in decoded_candidates
		)
		limitations.append("candidates: caller-supplied override (not reconstructed from history).")
	else:
		candidate_ids = json.loads(original.candidate_ids_json) if original.candidate_ids_json else []
		parsed_candidates = tuple(Option(id=candidate_id, description="") for candidate_id in candidate_ids)
		limitations.append(
			"candidates: reconstructed from candidate_ids_json (ids only -- original descriptions were never "
			"persisted and are empty here)."
		)

	candidate_source_enum = CandidateSource(candidate_source) if candidate_source else None
	if candidate_source_enum is None:
		limitations.append(
			"candidate_source: not persisted on Decision Call and not supplied here; will raise if the "
			"target policy version has a select question requiring it."
		)

	origin = DecisionOrigin(origin_type="Playground", owner_user=frappe.session.user)

	result = service.run_policy(
		policy=original.policy,
		state=state,
		candidates=parsed_candidates,
		candidate_source=candidate_source_enum,
		candidate_resolver_id=candidate_resolver_id,
		mode=service.MODE_MANUAL,
		surface=f"Replay:{original.surface or 'unknown'}"[:128],
		origin=origin,
		policy_version=target_policy_version,
	)

	return {
		"original_decision_call": original.name,
		"original_policy_version": original.policy_version,
		"target_policy_version": target_policy_version,
		"service_result": result,
		"limitations": limitations,
	}
