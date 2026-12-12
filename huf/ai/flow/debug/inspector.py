"""Per-step snapshots of a test run's variables.

Before each step of a test run the engine stores the run context (``input``, ``trigger``, step outputs, loop and
member variables) in the cache with a time to live and a size cap. Reads return a redacted copy (secret-looking
fields and personal data masked); the raw copy is only used to rewind and never leaves the server.
"""

from __future__ import annotations

import json

import frappe

from huf.ai.flow.debug import enabled
from huf.ai.flow.support.pii_mask import mask_pii

SNAPSHOT_TTL_SECONDS = 3600
MAX_RAW_BYTES = 256 * 1024  # bigger contexts are kept only as a marker: viewable as a note, not rewindable
MAX_VIEW_BYTES = 64 * 1024
MAX_STEPS = 100  # oldest snapshots of a run are dropped first
REDACTED = "[redacted]"
_SECRET_WORDS = ("password", "passwd", "secret", "token", "api_key", "apikey", "authorization", "credential", "private_key")


def _key(run: str, seq: int | str) -> str:
	return f"huf_flow_dbg:{run}:{seq}"


def _index_key(run: str) -> str:
	return f"huf_flow_dbg_idx:{run}"


def _ttl() -> int:
	try:
		return int(frappe.conf.get("huf_flow_debug_ttl_seconds") or SNAPSHOT_TTL_SECONDS)
	except (TypeError, ValueError):
		return SNAPSHOT_TTL_SECONDS


def is_debuggable(flow_run) -> bool:
	"""Only test runs, and only while the feature is on."""
	from huf.ai.flow.testrun.gate import is_test_run

	return enabled() and is_test_run(flow_run)


def _index(run: str) -> dict:
	return frappe.cache.get_value(_index_key(run)) or {"next": 1, "steps": []}


def record_step(flow_run, node_id: str, raw_context: str) -> int | None:
	"""Store the context as it is BEFORE ``node_id`` runs. Returns the snapshot's sequence number."""
	if not is_debuggable(flow_run):
		return None
	run = flow_run.name
	index = _index(run)
	seq = index["next"]
	size = len(raw_context.encode())
	truncated = size > MAX_RAW_BYTES
	frappe.cache.set_value(_key(run, seq), None if truncated else raw_context, expires_in_sec=_ttl())
	index["next"] = seq + 1
	index["steps"].append({"seq": seq, "node_id": node_id, "bytes": size, "truncated": truncated})
	for old in index["steps"][:-MAX_STEPS]:
		frappe.cache.delete_value(_key(run, old["seq"]))
	index["steps"] = index["steps"][-MAX_STEPS:]
	frappe.cache.set_value(_index_key(run), index, expires_in_sec=_ttl())
	return seq


def list_steps(run: str) -> list[dict]:
	"""Snapshots still held for the run, oldest first."""
	live = []
	for step in _index(run)["steps"]:
		if step["truncated"] or frappe.cache.get_value(_key(run, step["seq"])) is not None:
			live.append(step)
	return live


def _find(run: str, node_id: str, seq: int | None) -> dict | None:
	steps = [s for s in list_steps(run) if s["node_id"] == node_id and (seq is None or s["seq"] == int(seq))]
	return steps[-1] if steps else None


def raw_context(run: str, node_id: str, seq: int | None = None) -> str | None:
	"""The stored context text (server side only). None when expired, dropped or too big to keep."""
	step = _find(run, node_id, seq)
	return None if not step or step["truncated"] else frappe.cache.get_value(_key(run, step["seq"]))


def _looks_secret(key) -> bool:
	text = str(key).lower()
	return any(word in text for word in _SECRET_WORDS)


def redact(value, depth: int = 0):
	"""A copy of ``value`` with secret-looking fields hidden (the personal-data mask is applied on top by :func:`view`)."""
	if depth > 30:
		return REDACTED
	if isinstance(value, dict):
		return {k: (REDACTED if _looks_secret(k) and v not in (None, "") else redact(v, depth + 1)) for k, v in value.items()}
	if isinstance(value, list):
		return [redact(v, depth + 1) for v in value]
	return value


def _bound(roots: dict) -> tuple[dict, bool]:
	"""Keep the whole view under MAX_VIEW_BYTES by replacing the biggest roots with a size note."""
	cut = False
	sizes = {k: len(json.dumps(v, default=str)) for k, v in roots.items()}
	while sum(sizes.values()) > MAX_VIEW_BYTES and sizes:
		biggest = max(sizes, key=sizes.get)
		roots[biggest] = f"[too large to show: {sizes[biggest]} bytes]"
		sizes[biggest] = len(roots[biggest])
		cut = True
	return roots, cut


def view(run: str, node_id: str, seq: int | None = None) -> dict:
	"""The redacted, size-bounded variables a user sees at ``node_id``."""
	step = _find(run, node_id, seq)
	if not step:
		frappe.throw(frappe._("No snapshot for this step. It may have expired."), frappe.DoesNotExistError)
	if step["truncated"]:
		return {**step, "variables": {}, "note": "Too large to keep."}
	try:
		data = json.loads(frappe.cache.get_value(_key(run, step["seq"])) or "{}")
	except (TypeError, ValueError):
		data = {}
	outputs = data.pop("__node_outputs__", None) or {}
	roots = redact({**data, "steps": outputs})
	masked = mask_pii(roots)
	roots = masked if isinstance(masked, dict) else {}  # fail closed: a value that cannot be masked is not shown
	roots, cut = _bound(roots)
	return {**step, "variables": roots, "cut": cut}


def clear(run: str) -> None:
	for step in _index(run)["steps"]:
		frappe.cache.delete_value(_key(run, step["seq"]))
	frappe.cache.delete_value(_index_key(run))
