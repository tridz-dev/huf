"""Template-update text helpers (moved verbatim from gateway_webhook.py)."""

from __future__ import annotations

_TEMPLATE_BAD_STATES = frozenset({"REJECTED", "PAUSED", "DISABLED"})

_TEMPLATE_BAD_QUALITY = frozenset({"LOW", "RED"})
_TEMPLATE_KIND_FIELDS = {
	"quality": "message_template_quality_update",
	"category": "template_category_update",
}


def _template_update_text(update: dict, name: str) -> str | None:
	"""Operator-facing note for an update that needs attention, else None."""
	kind = update.get("kind") or ("quality" if "new_quality_score" in update else "category" if "new_category" in update else "status")
	if kind == "quality":
		score = str(update.get("new_quality_score") or "").upper()
		if score not in _TEMPLATE_BAD_QUALITY:
			return None
		previous = str(update.get("previous_quality_score") or "").upper()
		return f"Fallback template {name} quality dropped to {score}" + (f" (was {previous})" if previous else "")
	if kind == "category":
		new = str(update.get("new_category") or "").upper()
		if not new:
			return None
		previous = str(update.get("previous_category") or "").upper()
		return f"Fallback template {name} category changed to {new}" + (f" (was {previous})" if previous else "")
	state = str(update.get("event") or update.get("status") or "").upper()
	if state not in _TEMPLATE_BAD_STATES:
		return None
	reason = str(update.get("reason") or "").strip()
	return f"Fallback template {name} is {state}" + (f" ({reason})" if reason and reason != "NONE" else "")
