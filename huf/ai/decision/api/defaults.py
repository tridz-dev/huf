"""Default model and deployment semantics for the Models page and the pickers.

"Default" is scoped to one Decision Model: exactly one of its deployments is the default,
and it must be enabled and not failing. Uniqueness is enforced by the deployment's
``validate`` and by ``set_default_deployment``, which moves the flag in one save.
"""

from __future__ import annotations

import frappe
from frappe import _

from huf.ai.decision.api.common import require_capability


def is_usable_deployment(deployment: dict) -> bool:
	"""A deployment can serve calls when it is enabled and not known to be failing."""
	if not deployment.get("enabled"):
		return False
	# Mirrors the picker rule in the UI: any recorded health other than healthy/ok means failing.
	health = (deployment.get("health_status") or "").strip()
	return health in ("", "healthy", "ok")


def is_usable_model(model: dict) -> bool:
	"""A model is usable when it is enabled and, where deployments are known, one of them is usable."""
	if not model.get("enabled"):
		return False
	deployments = model.get("deployments")
	return deployments is None or any(is_usable_deployment(d) for d in deployments)


def resolve_default_deployment(deployments: list[dict]) -> str | None:
	"""The single deployment that is the default for one model.

	Default means: flagged ``is_default_for_model`` and usable; with several flagged (legacy
	rows written before uniqueness was enforced) the lowest ``priority`` number wins, then the
	name. A flagged deployment that is disabled or failing is never the default, and an
	unflagged model has no default (callers fall back to the first usable deployment by priority).
	"""
	flagged = [d for d in deployments if d.get("is_default_for_model") and is_usable_deployment(d)]
	flagged.sort(key=lambda d: (d.get("priority") or 0, d.get("name") or ""))
	return flagged[0]["name"] if flagged else None


@frappe.whitelist(methods=["POST"])
def set_default_deployment(name: str) -> dict:
	"""Make one deployment the default for its Decision Model; every other flag on that model is cleared.

	Requires ``decision.admin``. Exactly one deployment per model carries the flag afterwards,
	so the Models page shows one Default badge per model. The flag moves in one transaction
	(the previous holder is cleared first, so the per-model uniqueness check never trips).
	"""
	require_capability("decision.admin")
	target = frappe.get_doc("Decision Deployment", name)
	target.check_permission("write")
	if not target.decision_model:
		frappe.throw(_("The deployment has no decision model."))
	if not target.enabled:
		frappe.throw(_("A disabled deployment cannot be the default. Enable it first."))
	others = frappe.get_all(
		"Decision Deployment",
		filters={"decision_model": target.decision_model, "is_default_for_model": 1, "name": ["!=", target.name]},
		pluck="name",
	)
	for other in others:
		frappe.db.set_value("Decision Deployment", other, "is_default_for_model", 0)
	target.is_default_for_model = 1
	target.save()
	return {"name": target.name, "cleared": others}
