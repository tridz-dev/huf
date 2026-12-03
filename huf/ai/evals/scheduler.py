"""Scheduled evaluation triggers.

Why a dedicated DocType instead of the Automation runtime: an Automation Trigger can only fire the
existing action types (agent run, DocType action, flow). Running an Evaluation Run with a stored
``run_as`` user and a per-run cost cap is not expressible there without changing Automation itself,
so ``Evaluation Schedule`` owns its own cron loop, registered once in ``hooks.py`` (hourly).

Each due schedule starts one Evaluation Run as its ``run_as`` user (permission-checked on save and
again by the runner). At most one run per schedule is active at a time. When a run finishes, the
result is summarised as ``{passed, regressions, summary}`` and, if the schedule asked for it, an
email goes to the ``run_as`` user when the run regressed or failed.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import now_datetime

from huf.ai.evals.flags import evals_enabled

TERMINAL = ("Completed", "Failed", "Cancelled")


def is_valid_cron(expression: str | None) -> bool:
	if not expression or not str(expression).strip():
		return False
	from croniter import croniter

	return croniter.is_valid(str(expression).strip())


def next_run_after(expression: str, after):
	"""Next fire time strictly after ``after`` (naive datetime, same convention as Frappe Datetime)."""
	from croniter import croniter

	return croniter(str(expression).strip(), after).get_next(type(after))


def summarize_run(run_name: str) -> dict:
	"""Exit-code friendly summary of a run: ``passed`` is None while the run is still in progress."""
	from huf.ai.evals.metrics import run_metrics

	run = frappe.db.get_value(
		"Evaluation Run",
		run_name,
		["status", "case_total", "case_passed", "case_failed", "case_errored", "total_cost", "baseline_run"],
		as_dict=True,
	)
	if not run:
		frappe.throw(_("Evaluation Run {0} was not found.").format(run_name), frappe.DoesNotExistError)
	if run.status not in TERMINAL:
		return {
			"run": run_name,
			"status": run.status,
			"passed": None,
			"regressions": 0,
			"regressed": False,
			"summary": _("Run {0} is {1}.").format(run_name, run.status),
		}
	regression = {}
	if run.baseline_run:
		regression = run_metrics(run_name).get("regression") or {}
	regressions = len(regression.get("newly_failing") or [])
	regressed = bool(regression.get("regressed"))
	failed = (run.case_failed or 0) + (run.case_errored or 0)
	passed = run.status == "Completed" and failed == 0 and not regressed
	summary = _("{0}: {1}/{2} passed, {3} failed, {4} errored, {5} regression(s), cost ${6:.4f}.").format(
		run.status,
		run.case_passed or 0,
		run.case_total or 0,
		run.case_failed or 0,
		run.case_errored or 0,
		regressions,
		float(run.total_cost or 0),
	)
	return {
		"run": run_name,
		"status": run.status,
		"passed": passed,
		"regressions": regressions,
		"regressed": regressed,
		"summary": str(summary),
	}


def run_due_schedules() -> None:
	"""Hourly entrypoint: finish runs that ended, then start every due schedule."""
	if not evals_enabled():
		return
	finish_finished_runs()
	now = now_datetime().replace(microsecond=0)
	due = frappe.get_all(
		"Evaluation Schedule",
		filters={"enabled": 1, "next_run": ["<=", now]},
		pluck="name",
		limit_page_length=500,
	)
	for name in due:
		try:
			start_scheduled_run(name)
		except Exception:  # noqa: BLE001  (one broken schedule must not stop the others)
			frappe.log_error(title="Evaluation Schedule failed", message=frappe.get_traceback())


def start_scheduled_run(name: str) -> str | None:
	"""Start one Evaluation Run for ``name`` as its ``run_as`` user. Returns the run name, or None when skipped."""
	from huf.ai.evals import runner

	sched = frappe.get_doc("Evaluation Schedule", name)
	if sched.active_run and frappe.db.get_value("Evaluation Run", sched.active_run, "status") not in TERMINAL:
		return None  # concurrency guard: one active run per schedule

	original_user = frappe.session.user
	run_name = None
	summary = None
	try:
		frappe.set_user(sched.run_as)
		run_name = runner.start_run(
			sched.dataset,
			sched.agent,
			config_variant=sched.config_variant_json or None,
			trigger="scheduled",
			cost_budget_usd=sched.cost_budget_usd,
			baseline_run=sched.baseline_run or None,
			enqueue=True,
		)
	except Exception as exc:  # noqa: BLE001
		summary = _("Could not start run: {0}").format(str(exc)[:300])
	finally:
		frappe.set_user(original_user)

	values = {
		"last_run": now_datetime(),
		"next_run": next_run_after(sched.cron_expression, now_datetime()),
		"active_run": run_name,
	}
	if summary:
		values.update({"active_run": None, "last_summary": summary, "last_regressed": 0})
	frappe.db.set_value("Evaluation Schedule", name, values, update_modified=False)
	frappe.db.commit()
	return run_name


def finish_finished_runs() -> None:
	"""Record the outcome of schedules whose active run reached a terminal state, and notify on regressions."""
	active = frappe.get_all(
		"Evaluation Schedule",
		filters={"active_run": ["is", "set"]},
		fields=["name", "active_run", "run_as", "notify_on_regression"],
	)
	for sched in active:
		status = frappe.db.get_value("Evaluation Run", sched.active_run, "status")
		if status not in TERMINAL:
			continue
		try:
			result = summarize_run(sched.active_run)
			frappe.db.set_value(
				"Evaluation Schedule",
				sched.name,
				{
					"active_run": None,
					"last_regressed": 1 if (result["regressed"] or result["passed"] is False) else 0,
					"last_summary": result["summary"][:140],
				},
				update_modified=False,
			)
			if sched.notify_on_regression and result["passed"] is False:
				_notify(sched, result)
		except Exception:  # noqa: BLE001
			frappe.log_error(title="Evaluation Schedule finish failed", message=frappe.get_traceback())
		frappe.db.commit()


def _notify(sched, result: dict) -> None:
	email = frappe.db.get_value("User", sched.run_as, "email")
	if not email:
		return
	frappe.sendmail(
		recipients=[email],
		subject=_("Evaluation regression: {0}").format(sched.name),
		message=_("Scheduled evaluation {0} did not pass. {1}").format(sched.name, result["summary"]),
		reference_doctype="Evaluation Run",
		reference_name=result["run"],
		now=False,
	)
