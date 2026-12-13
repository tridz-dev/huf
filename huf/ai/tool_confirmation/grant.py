"""Try-panel one-shot grant fields for a parked draft-test card."""

from __future__ import annotations

import json


def _grant_field(doc) -> dict:
	"""``grant_key`` lets the Try panel approve this parked call once in a draft test (see draft_approvals)."""
	# Only draft-test rows carry a grant: a real pending row must not be replayable from the Try panel.
	if not str(getattr(doc, "name", "") or "").startswith("draft-"):
		return {}
	if getattr(doc, "state", None) != "pending" or not getattr(doc, "raw_args", None):
		return {}
	try:
		from huf.ai import draft_approvals

		key = draft_approvals.grant_key(doc.tool, json.loads(doc.raw_args))
		return {
			"grant_key": key,
			"grant_tool": doc.tool,
			"grant_nonce": draft_approvals.issue_nonce(key, doc.get("agent") if hasattr(doc, "get") else None),
		}
	except Exception:
		return {}
