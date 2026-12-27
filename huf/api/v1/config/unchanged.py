"""Plan fast path for a resource the request does not change (Q-46).

An item is a noop without running its kind's checks (``prepare``, ``issues``, ``diff``; for a Flow the graph validator)
when all of these hold:

* its kind opts in (``Applier.skip_unchanged``: its whole live state is its own record) and is not external;
* its manifest delivers no secret reference (secret drift is judged by the kind);
* the ledger records the same content hash for it, and its live record exists and was not modified after the engine
  last wrote or adopted it (``modified`` <= ``applied_at``), so nobody edited it since;
* every record it references still exists, and the caller may still read it.

Anything else takes the full path. ``full_check`` in the request turns the fast path off (for example to see warnings
again, or after a referenced resource changed outside the bundle). The plan id is the same either way: a noop item
carries the same action, hash, changes and live ``modified``.
"""

from __future__ import annotations

import frappe
from frappe.utils import get_datetime

from huf.api.v1.config import ledger


def unchanged(m, applier, new_hash: str, manifest_keys: set) -> dict | None:
	"""``{"docname", "doctype", "live_modified"}`` when the item may skip its checks, else None."""
	if not applier.skip_unchanged or applier.external or applier.secret_fingerprint(m):
		return None
	row = frappe.db.get_value(
		ledger.LEDGER, ledger.record_name(m.kind, m.name), ["content_hash", "docname", "applied_at"], as_dict=True
	)
	if not row or row.content_hash != new_hash or not row.docname or not row.applied_at:
		return None
	doctype = applier.doctype_for(row.docname)
	modified = frappe.db.get_value(doctype, row.docname, "modified")
	if not modified or get_datetime(modified) > get_datetime(row.applied_at):
		return None
	for ref_kind, ref_doctype, ref_name in applier.references(m):
		if (ref_kind, ref_name) not in manifest_keys and not frappe.db.exists(ref_doctype, ref_name):
			return None
	live = frappe.get_doc(doctype, row.docname)
	if not applier.check_permission("read", m, live):
		return None
	return {"docname": row.docname, "doctype": doctype, "live_modified": str(live.get("modified") or "")}
