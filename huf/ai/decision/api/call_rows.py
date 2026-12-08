"""Row helpers for the Decision Call list API."""

from __future__ import annotations

import frappe


def fill_list_providers(rows: list[dict]) -> None:
	"""Fill ``resolved_provider`` from each row's deployment, with one batched lookup for the page."""
	missing = {r["resolved_deployment"] for r in rows if r.get("resolved_deployment") and not r.get("resolved_provider")}
	if not missing:
		return
	providers = {
		d["name"]: d["provider"]
		for d in frappe.get_all(
			"Decision Deployment", filters={"name": ["in", sorted(missing)]}, fields=["name", "provider"]
		)
	}
	for row in rows:
		if not row.get("resolved_provider"):
			row["resolved_provider"] = providers.get(row.get("resolved_deployment"))
