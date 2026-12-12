# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Re-invocation rules for Agent Procedure Runs (terminal no-op, resume skips done work)."""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any

#: Run statuses that must never be advanced again.
TERMINAL_STATUSES = ("Completed", "Cancelled")


def terminal_result(run) -> tuple[str, Any, str | None] | None:
	"""``(status, output, error)`` cached on a Completed/Cancelled run, else None."""
	if run.status == "Completed":
		out = run.output_payload
		if isinstance(out, str):
			try:
				out = json.loads(out) if out else None
			except ValueError:
				pass
		return ("Completed", out, None)
	if run.status == "Cancelled":
		return ("Cancelled", None, f"Agent Procedure Run {run.name} was cancelled")
	return None


class ResumeState:
	"""Tracks which step rows already hold a Completed result so a resume does not repeat them.

	Visits are matched per node id in order, so a node run several times (foreach) replays its
	stored results first and only executes for real once they are exhausted.
	"""

	def __init__(self, steps) -> None:
		self._done: dict[str, list] = defaultdict(list)
		for row in steps or []:
			if row.status == "Completed" and row.node_id:
				self._done[row.node_id].append(row)
		self._active: dict[str, Any] = {}

	def begin(self, node) -> bool:
		"""True when this visit replays a stored Completed step (its row is left untouched)."""
		queue = self._done.get(node.id)
		if queue:
			self._active[node.id] = queue.pop(0)
			return True
		return False

	def replay_output(self, node) -> tuple[bool, Any]:
		row = self._active.get(node.id)
		if row is None:
			return False, None
		raw = row.output_json
		return True, (json.loads(raw) if isinstance(raw, str) and raw else None)

	def finish(self, node) -> bool:
		return self._active.pop(node.id, None) is not None

	@staticmethod
	def start_row(run, node):
		"""Row for a real execution: reuse a prior Failed/Running row (a retry), else append."""
		for row in reversed(run.steps):
			if row.node_id == node.id and row.status in ("Failed", "Running"):
				row.attempt = (getattr(row, "attempt", 0) or 0) + 1
				return row
		row = run.append("steps", {})
		row.attempt = 1
		return row
