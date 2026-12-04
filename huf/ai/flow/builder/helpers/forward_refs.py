"""Forward references in one ops batch: ``add_node`` with ``next`` pointing at a step added later in the same batch."""

from __future__ import annotations


def batch_new_ids(ops: list) -> set[str]:
	"""Ids that ``add_node`` operations of this batch give to their steps."""
	return {
		op["id"]
		for op in ops
		if isinstance(op, dict) and op.get("op") == "add_node" and isinstance(op.get("id"), str)
	}


def split_forward_next(op: dict, existing_ids: set, batch_ids: set) -> tuple[dict, str | None]:
	"""``(op, None)`` unless ``op.next`` names a step that only a later op creates; then ``(op without next, target)``."""
	target = op.get("next")
	if (
		op.get("op") == "add_node"
		and isinstance(target, str)
		and target not in existing_ids
		and target in batch_ids
	):
		return {k: v for k, v in op.items() if k != "next"}, target
	return op, None
