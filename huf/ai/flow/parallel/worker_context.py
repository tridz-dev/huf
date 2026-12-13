# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Run a step that needs the database or an agent on a worker thread (opt-in, see ``safety.WORKER_STEP_TYPES``).

Frappe keeps its database connection, session and flags in a thread-bound ``frappe.local``. A worker thread starts
with none of it, and must never borrow the orchestrating thread's connection. :class:`FlowWorkerContext` is captured
on the orchestrating thread and :meth:`FlowWorkerContext.call` runs one callable on a worker thread with:

* its own connection (``frappe.init`` + ``frappe.connect``), the parent's user, language and test flags;
* an explicit commit when the callable succeeds, a rollback when it raises, and ``frappe.destroy`` either way;
* the parent's :class:`~huf.ai.run_budget.RunBudget` (a ContextVar, which a fresh thread does not inherit);
* the one-step-test scope when the parent is inside one;
* a :class:`WorkerFlowRunProxy` instead of the ``Agent Flow Run`` document: reads pass through, writes are recorded
  and dropped, and ``conversation`` is ``None`` so concurrent ``agent.run`` branches never share (or lock) one.

ERP caveat: every branch commits on its own connection, so two branches that change the SAME record (a Sales Order,
a Stock Ledger row, the same stock item) are not serialized. The database serializes row writes, and the later
branch can fail with a lock wait or timestamp mismatch, or overwrite what the other saved. Keep branches on
different records; if they must share one, do not run them in parallel.
"""

from __future__ import annotations

import contextvars
from collections.abc import Callable
from typing import Any

import frappe

#: ``frappe.flags`` that must follow a step onto a worker thread. ``frappe.init`` there starts with empty flags, so
#: without this a flow tool called from a parallel ``agent.run`` would restart the flow-tool recursion guard at zero.
CARRIED_FLAGS = ("huf_flow_tool_depth", "huf_flow_tool_ancestry")


def _safe_attr(obj: Any, attr: str, default: Any = None) -> Any:
	"""``getattr`` that also treats an unbound ``frappe.local`` (RuntimeError) as absent."""
	try:
		return getattr(obj, attr, default)
	except RuntimeError:
		return default


class WorkerFlowRunProxy:
	"""``Agent Flow Run`` as a worker thread sees it: readable, never written, no shared conversation."""

	_is_parallel_worker = True

	def __init__(self, flow_run: Any):
		self._target = flow_run
		self.conversation = None
		self.recorded_db_sets: dict[str, Any] = {}

	def __getattr__(self, name: str) -> Any:
		# only called for names not found on the proxy itself
		return getattr(self._target, name)

	def get(self, key: str, default: Any = None) -> Any:
		getter = getattr(self._target, "get", None)
		return getter(key, default) if callable(getter) else getattr(self._target, key, default)

	def db_set(self, field: Any, value: Any = None, *args, **kwargs) -> None:
		if isinstance(field, dict):
			self.recorded_db_sets.update(field)
		else:
			self.recorded_db_sets[field] = value

	def save(self, *args, **kwargs) -> None:
		return None

	def reload(self, *args, **kwargs) -> WorkerFlowRunProxy:
		return self


class FlowWorkerContext:
	"""Parent-thread state, captured once, applied around each worker call."""

	def __init__(self, flow_run: Any):
		self.flow_run = flow_run
		local = getattr(frappe, "local", None)
		self.site = _safe_attr(local, "site")
		self.sites_path = _safe_attr(local, "sites_path")
		self.lang = _safe_attr(local, "lang")
		self.user = _safe_attr(_safe_attr(frappe, "session"), "user")
		flags = _safe_attr(frappe, "flags")
		self.in_test = bool(_safe_attr(flags, "in_test", False))
		self.mute_emails = bool(_safe_attr(flags, "mute_emails", False))
		self.carried_flags = {
			name: value for name in CARRIED_FLAGS if (value := _safe_attr(flags, name)) is not None
		}
		self.budget = self._peek_budget()
		self.step_test_active = self._step_test_active()

	@staticmethod
	def _peek_budget() -> Any:
		try:
			from huf.ai.run_budget import peek_current_budget

			return peek_current_budget()
		except Exception:  # noqa: BLE001 -- no budget is the same as none set
			return None

	@staticmethod
	def _step_test_active() -> bool:
		try:
			from huf.ai.flow.testrun import gate

			return bool(gate.step_test_active())
		except Exception:  # noqa: BLE001 -- unbound frappe: not in a step test
			return False

	def proxy(self) -> WorkerFlowRunProxy:
		return WorkerFlowRunProxy(self.flow_run)

	def call(self, fn: Callable[[], Any]) -> Any:
		"""Run ``fn()`` on the CURRENT (worker) thread inside a fresh, empty context with its own connection."""
		return contextvars.Context().run(self._run, fn)

	def _run(self, fn: Callable[[], Any]) -> Any:
		if not self.site:
			raise RuntimeError("A parallel branch step needs a bound site.")  # noqa: TRY003
		kwargs = {"site": self.site}
		if self.sites_path:
			kwargs["sites_path"] = self.sites_path
		frappe.init(**kwargs)
		connected = False
		try:
			frappe.connect()
			connected = True
			if self.user:
				frappe.set_user(self.user)
			if self.lang:
				frappe.local.lang = self.lang
			frappe.flags.in_test = self.in_test
			frappe.flags.mute_emails = self.mute_emails
			for name, value in self.carried_flags.items():
				setattr(frappe.flags, name, list(value) if isinstance(value, list) else value)
			if self.budget is not None:
				from huf.ai.run_budget import set_current_budget

				set_current_budget(self.budget)
			if self.step_test_active:
				from huf.ai.flow.testrun import gate

				with gate.step_test_scope():
					result = fn()
			else:
				result = fn()
			frappe.db.commit()
		except BaseException:
			if connected:
				try:
					frappe.db.rollback()
				except Exception:  # noqa: BLE001, S110 -- keep the original error
					pass
			raise
		else:
			return result
		finally:
			frappe.destroy()
