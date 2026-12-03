"""Pure, frappe-free call-ledger primitives shared by the desktop executor and run attempts (T01-PR4).

Moved verbatim from ``huf.ai.desktop.executor`` (``_call_sig``) so the server-side
idempotency layer and the desktop replay guard identify a call the same way.
"""

from __future__ import annotations

import hashlib
import json


def call_sig(op, params) -> str:
	"""Hash of (op, canonical params): identifies WHAT a call does, independent of its id."""
	try:
		canonical = json.dumps(params, sort_keys=True, separators=(",", ":"), default=str)
	except (TypeError, ValueError):
		canonical = repr(params)
	return hashlib.sha256(f"{op}\0{canonical}".encode("utf-8")).hexdigest()


def ledger_entry(sig: str, op: str, at, final=None) -> dict:
	"""Shape of one ledger entry (desktop Redis ledger and its replay snapshot)."""
	return {"sig": sig, "op": op, "at": at, "final": final}
