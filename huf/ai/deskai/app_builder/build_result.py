"""Result summary for a finished (or failed) staged app build.

``get_app_build`` only reports stage keys and counts. This returns what the build actually
created, as plain ``{kind, name}`` rows, so the panel can link to each artefact.
"""

from __future__ import annotations

import frappe

from huf.ai.api_support import require_permission
from huf.ai.deskai.app_builder import build_runs
from huf.ai.deskai.contracts import VERSION

# Stage kinds that are plumbing, not something a person would open.
HIDDEN_KINDS = {"module", "home_block", "landing"}
KIND_ALIASES = {"doctype": "doctype", "report": "report", "workspace": "workspace"}


def _artefacts(run: dict) -> list[dict[str, str]]:
	rows = []
	from huf.ai.deskai.app_builder.apply import _is_relative_report

	relative = {r["name"] for r in run["blueprint"].get("reports", []) if _is_relative_report(r)}
	for stage in run["stages"]:
		kind = stage.get("kind")
		if kind in HIDDEN_KINDS or kind not in KIND_ALIASES:
			continue
		name = stage.get("name") or ""
		if kind == "workspace":
			name = run["title"]
		rows.append(
			{
				"kind": "relative_report" if kind == "report" and name in relative else KIND_ALIASES[kind],
				"name": name,
				"status": stage.get("status") or "pending",
			}
		)
	return rows


def build_result(run: dict) -> dict:
	stages = run["stages"]
	return {
		"version": VERSION,
		"status": run["status"],
		"title": run["title"],
		"error": run.get("error") or None,
		"done": sum(1 for s in stages if s.get("status") == "done"),
		"total": len(stages),
		"artefacts": _artefacts(run),
	}


@frappe.whitelist()
def get_build_result(build_id: str):
	require_permission(frappe.session.user != "Guest", "Authentication is required")
	run = build_runs._authorize(build_id)  # owner-only, same gate as get_app_build
	return {"build_id": build_id, **build_result(run)}
