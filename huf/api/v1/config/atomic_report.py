"""What an atomic apply cannot undo: items that already reached a third party.

An atomic apply rolls back every local write when one item fails. An external item (a template submitted to Meta, a
form uploaded, a number linked) has already left the database, so the rollback cannot take it back, and deleting it at the
third party is not safe to do on the caller's behalf (an approved template cannot be deleted at all). The result says so:
those items get the status ``kept_external`` (not ``rolled_back``) and ``external_kept`` lists them, so the caller knows what
now exists outside Huf. A retry with the same manifests plans those items again, and an external kind may then report that the object already
exists: remove it at the third party (or leave it, if it is what was wanted) and apply again.
"""

from __future__ import annotations

EXTERNAL_KEPT_NOTE = (
	"Some items had already reached a third party before the failure. They cannot be undone from here, so they stay "
	"(status kept_external); the other items were rolled back. Fix the failure and apply again."
)


def mark_external_kept(items: list[dict], floor: int, result: dict) -> None:
	"""Re-label the external items that an atomic rollback could not take back, and list them on ``result``."""
	kept = []
	for index, item in enumerate(items):
		if item.get("status") == "rolled_back" and item.get("external") and index >= floor:
			item["status"] = "kept_external"
			kept.append({"kind": item["kind"], "name": item["name"], "docname": item.get("docname"), "operation_id": item.get("operation_id")})
	if kept:
		result["external_kept"] = kept
		result["atomic_external"] = EXTERNAL_KEPT_NOTE
