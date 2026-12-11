"""Eval analytics: how a set's scores move across runs. Reads stored run metrics only."""

from __future__ import annotations

import json

import frappe

TREND_LIMIT = 50


def eval_trend(eval_set: str, limit: int = TREND_LIMIT) -> list[dict]:
	"""One point per (finished run, deployment), oldest first: accuracy, p95 latency and cost.

	Uses the ``metrics_json`` stored on each Done run, so there is no query over Decision Calls.
	"""
	rows = frappe.get_list(
		"Decision Eval Run",
		filters={"eval_set": eval_set, "status": "Done"},
		fields=["name", "finished_at", "policy_version", "metrics_json"],
		order_by="finished_at desc",
		limit_page_length=max(1, min(int(limit), 200)),
	)
	points: list[dict] = []
	for row in reversed(rows):
		try:
			by_deployment = (json.loads(row.metrics_json or "{}") or {}).get("by_deployment") or {}
		except ValueError:
			continue
		for deployment, item in by_deployment.items():
			points.append(
				{
					"run": row.name,
					"finished_at": str(row.finished_at) if row.finished_at else None,
					"policy_version": row.policy_version,
					"deployment": deployment,
					"accuracy": item.get("accuracy"),
					"n_correct": item.get("n_correct"),
					"n_cases": item.get("n_cases"),
					"p95_latency_ms": item.get("p95_latency_ms"),
					"total_cost": item.get("total_cost"),
				}
			)
	return points
