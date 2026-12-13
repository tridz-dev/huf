"""Shadow-mode layout pattern choice via a dedicated Decision Policy (WorldEF W19).

Given the W9 design digest and a page purpose, ask Jev which W5 pattern fits. The answer is only recorded next to the
pattern the LLM actually chose; it never changes a plan. Flag `huf_deskai_pattern_jev` (site_config, default 0).
Any error, timeout (> 1.5 s), low confidence or off-registry name is a no-op (`None`, nothing returned to callers).
"""

from __future__ import annotations

import json
import os
import time
from typing import Any

import frappe

FLAG = "huf_deskai_pattern_jev"
POLICY_NAME = "deskai-pattern-choice"
QUESTION_ID = "pattern"
LATENCY_BUDGET_MS = 1500
MIN_CONFIDENCE = 0.5
LOG_NAME = "deskai_pattern_jev.jsonl"

_DESCRIPTIONS = {
	"work_queue": "Items that need action now: a filtered table with row actions and quick-filter chips",
	"browse_detail": "Find a record, then read its details and history",
	"overview": "Dashboard: a few stat cards, a chart and what needs attention",
	"board": "Cards grouped into columns by a status field",
	"schedule": "Things that happen at a time, grouped by day",
	"entry": "A short form to create one record",
}


def enabled() -> bool:
	return frappe.conf.get(FLAG, 0) in (1, "1", True, "true", "True")


def pattern_names() -> tuple[str, ...]:
	from huf.ai.deskai.studio_authoring.patterns import REGISTRY

	return tuple(sorted(REGISTRY))


def policy_definition() -> dict[str, Any]:
	names = pattern_names()
	return {
		"policy_id": POLICY_NAME,
		"version": 1,
		"minimum_confidence": MIN_CONFIDENCE,
		"fallback_action": None,
		"store_state": False,
		"max_state_bytes": 8192,
		"required_modalities": ["text"],
		"state_bindings": [{"name": "purpose", "path": "purpose"}, {"name": "digest", "path": "digest"}],
		"questions": [
			{
				"id": QUESTION_ID,
				"kind": "select",
				"instructions": "Choose the page layout pattern that best fits the page purpose, given the site context.",
				"options": [{"id": n, "description": _DESCRIPTIONS.get(n, n)} for n in names],
				"allow_none": False,
			}
		],
	}


def _default_model() -> str | None:
	from huf.ai.decision.seeds.default_model import seeded_default_model

	return seeded_default_model()


def ensure_policy() -> str | None:
	"""Idempotently create and publish the dedicated policy. Returns its name, or None when unavailable."""
	try:
		if not frappe.db.exists("DocType", "Decision Policy"):
			return None
		name = frappe.db.get_value("Decision Policy", {"policy_name": POLICY_NAME}, "name")
		definition = json.dumps(policy_definition(), sort_keys=True)
		if name:
			doc = frappe.get_doc("Decision Policy", name)
			if doc.definition_json == definition and doc.current_version:
				return name
		else:
			model = _default_model()
			doc = frappe.get_doc(
				{
					"doctype": "Decision Policy",
					"policy_name": POLICY_NAME,
					"purpose": "Generic",
					"description": "DeskAI layout pattern selection (shadow mode). Never changes a plan.",
					"default_model": model,
					"definition_json": definition,
					"schema_version": "1.0",
					"enabled": 1,
				}
			).insert(ignore_permissions=True)
		doc.definition_json, doc.enabled = definition, 1
		if not doc.default_model:
			# Explicit default_model (never the seeded demo policies' shared one): a policy without it 422s.
			doc.default_model = _default_model()
		doc.save(ignore_permissions=True)
		doc.publish_version()
		return doc.name
	except Exception:  # noqa: BLE001
		frappe.logger().debug("deskai pattern policy setup skipped", exc_info=True)
		return None


def _decide(digest: str, purpose: str):
	from huf.ai.decision import service
	from huf.ai.decision.types import CandidateSource, DecisionOrigin, Option

	policy = ensure_policy()
	if not policy:
		return None
	options = tuple(Option(id=n, description=_DESCRIPTIONS.get(n, n)) for n in pattern_names())
	return service.run_policy(
		policy,
		state={"purpose": purpose[:300], "digest": digest},
		candidates=options,
		candidate_source=CandidateSource.POLICY_OPTIONS,
		candidate_resolver_id="deskai_pattern_choice",
		mode=service.MODE_MANUAL,
		surface="Generic",
		origin=DecisionOrigin(origin_type="API", owner_user=getattr(frappe.session, "user", None)),
		latency_budget_ms=LATENCY_BUDGET_MS,
	)


def jev_pick(digest: str, purpose: str) -> dict[str, Any] | None:
	"""Return {pick, confidence, latency_ms, input_tokens, output_tokens, decision_call} or None (no-op)."""
	if not enabled():
		return None
	started = time.monotonic()
	try:
		result = _decide(digest, purpose)
		wall_ms = (time.monotonic() - started) * 1000
		response = getattr(result, "response", None)
		if response is None or str(getattr(response.status, "value", response.status)) != "success":
			return None
		answer = response.answers.get(QUESTION_ID)
		if answer is None or answer.value not in pattern_names():
			return None
		latency = response.latency_ms if response.latency_ms is not None else wall_ms
		confidence = answer.confidence
		if latency > LATENCY_BUDGET_MS or confidence is None or confidence < MIN_CONFIDENCE:
			return None
		return {
			"pick": answer.value,
			"confidence": confidence,
			"latency_ms": round(latency, 1),
			"input_tokens": response.usage.input_tokens,
			"output_tokens": response.usage.output_tokens,
			"decision_call": getattr(result, "decision_call", None),
		}
	except Exception:  # noqa: BLE001
		frappe.logger().debug("deskai pattern jev skipped", exc_info=True)
		return None


def _log_path() -> str:
	return frappe.get_site_path("private", "logs", LOG_NAME)


def _append(record: dict[str, Any]) -> None:
	path = _log_path()
	os.makedirs(os.path.dirname(path), exist_ok=True)
	with open(path, "a", encoding="utf-8") as fh:
		fh.write(json.dumps(record, sort_keys=True) + "\n")


def shadow_compare(digest: str, purpose: str, llm_pick: str) -> dict[str, Any] | None:
	"""Record Jev's pick next to the LLM's. Returns the log record, or None when off/no-op. Never raises."""
	if not enabled():
		return None
	try:
		jev = jev_pick(digest, purpose)
		if jev is None:
			return None
		record = {
			"ts": time.time(),
			"purpose": purpose[:120],
			"llm_pick": llm_pick,
			"agree": jev["pick"] == llm_pick,
			**jev,
		}
		_append(record)
		return record
	except Exception:  # noqa: BLE001
		return None


def observe_llm_pick(prompt: str, purpose: str, llm_pick: str) -> None:
	"""Hook for the plan validator: queue the comparison; zero added latency, never raises."""
	if not enabled() or llm_pick not in pattern_names():
		return
	try:
		from huf.ai.deskai.tools.design_context import build_digest

		frappe.enqueue(
			"huf.ai.deskai.tools.pattern_choice.shadow_compare",
			queue="short",
			digest=build_digest(prompt),
			purpose=purpose,
			llm_pick=llm_pick,
		)
	except Exception:  # noqa: BLE001
		pass


def summary(limit: int = 1000) -> dict[str, Any]:
	"""Agreement rate over the last `limit` recorded comparisons."""
	rows: list[dict[str, Any]] = []
	try:
		with open(_log_path(), encoding="utf-8") as fh:
			for line in fh.readlines()[-limit:]:
				try:
					rows.append(json.loads(line))
				except ValueError:
					continue
	except OSError:
		pass
	n = len(rows)
	agree = sum(1 for r in rows if r.get("agree"))
	lat = sorted(r["latency_ms"] for r in rows if r.get("latency_ms") is not None)
	return {
		"compared": n,
		"agree": agree,
		"agreement_rate": round(agree / n, 3) if n else None,
		"p50_latency_ms": lat[len(lat) // 2] if lat else None,
		"input_tokens": sum(r.get("input_tokens") or 0 for r in rows),
		"output_tokens": sum(r.get("output_tokens") or 0 for r in rows),
	}
