# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Per-branch isolated run context and the deterministic merge back into the parent. Pure: no ``frappe``."""

from __future__ import annotations

import copy
from collections.abc import Iterable, Mapping
from typing import Any

from huf.ai.graph.executor import GraphContext


def fork_context(parent: GraphContext) -> GraphContext:
	"""A private copy of ``parent``: a branch can read everything the parent knew, and write nothing back by itself."""
	child = GraphContext(
		copy.deepcopy(parent.data),
		run_id=parent.run_id,
		mode=parent.mode,
		metadata=copy.deepcopy(parent.metadata),
	)
	child.node_outputs = copy.deepcopy(parent.node_outputs)
	child.foreach_frames = copy.deepcopy(parent.foreach_frames)
	child.member = copy.deepcopy(parent.member)
	child.step_ids = parent.step_ids
	child.loop_vars = parent.loop_vars
	return child


def merge_outputs(parent: GraphContext, branch_outputs: Iterable[Mapping[str, Any]]) -> None:
	"""Record every branch's node outputs on ``parent`` in branch order (never completion order).

	Branch members are unique per branch (publish validation), so keys never collide; a collision would mean the
	same step ran twice, and the later branch index wins deterministically.
	"""
	for outputs in branch_outputs:
		for node_id, output in outputs.items():
			parent.record_output(node_id, output)
