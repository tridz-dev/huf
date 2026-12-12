# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Replay-guard wiring for the Procedure runner's ``RECOVERY_RETRY`` write path.

Opt-in: with ``replay_guard_enabled=False`` (the default) nothing here is consulted and a
failed write is retried exactly as it was before the guard existed. The guard only ever
sits in front of the single bounded retry, never the first attempt.

``status_check_fn`` / ``fence_fn`` are optional per-run hooks. A ``status_resolvable`` or
``fenceable`` tool can only have its retry admitted when the matching hook is supplied
and answers favourably; without the hook both levels behave like ``none`` (retry
rejected). A raising or malformed hook is treated as "no answer", so a broken hook can
only make the guard stricter, never looser.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from huf.ai.graph.replay.guard import GuardDecision, RecoverySession, ReplayGuard

__all__ = ["FenceFn", "ReplayGuardHooks", "StatusCheckFn"]

StatusCheckFn = Callable[[str], Literal["COMMITTED", "NOT_COMMITTED", "UNKNOWN"]]
FenceFn = Callable[[str], bool]


class ReplayGuardHooks:
	"""Mixin for the runner. Expects ``self.classify_tool`` to be set by the host class."""

	classify_tool: Callable[[str], Any] | None

	def _init_replay_guard(
		self,
		replay_guard_enabled: bool,
		status_check_fn: StatusCheckFn | None,
		fence_fn: FenceFn | None,
	) -> None:
		# Run-scoped, in-memory, never shared across runs or workers.
		self.replay_guard_enabled = replay_guard_enabled
		self._replay_guard = ReplayGuard()
		self._recovery_session = RecoverySession()
		self.status_check_fn = status_check_fn
		self.fence_fn = fence_fn

	def _recovery_guarantee(self, tool_id: str) -> str:
		"""Declared recovery guarantee for ``tool_id``; undeclared or unclassifiable is
		``"none"`` (the safest level)."""
		if self.classify_tool is None:
			return "none"
		try:
			perm = self.classify_tool(tool_id)
		except Exception:  # noqa: BLE001 -- unclassifiable is treated as "none", fail closed
			return "none"
		return getattr(perm, "recovery_guarantee", None) or "none"

	def _resolve_status_check(self, operation_key: str) -> None:
		if self.status_check_fn is None:
			return
		try:
			status = self.status_check_fn(operation_key)
		except Exception:  # noqa: BLE001 -- fail closed: an unresolved status blocks the retry
			return
		if status in ("COMMITTED", "NOT_COMMITTED", "UNKNOWN"):
			self._recovery_session.record_status_check(operation_key, status)

	def _resolve_fence(self, operation_key: str) -> None:
		if self.fence_fn is None:
			return
		try:
			fenced = bool(self.fence_fn(operation_key))
		except Exception:  # noqa: BLE001 -- fail closed: a failed fence never unlocks a retry
			return
		self._recovery_session.record_fence(operation_key, fenced=fenced)

	def _replay_precheck(self, tool_id: str, operation_key: str) -> GuardDecision | None:
		"""Decision for the retry of a failed write, or ``None`` when the guard is off."""
		if not self.replay_guard_enabled:
			return None
		guarantee = self._recovery_guarantee(tool_id)
		if guarantee == "status_resolvable":
			self._resolve_status_check(operation_key)
		elif guarantee == "fenceable":
			self._resolve_fence(operation_key)
		return self._replay_guard.check(
			operation_key=operation_key,
			tool_guarantee=guarantee,
			recovery_session=self._recovery_session,
		)
