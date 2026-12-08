"""Durable, resumable staged app builds.

The approved blueprint is snapshotted with its hash and approval id. Stages run in a
background job; each one skips artifacts that already exist and is committed on its own, so
an interrupted build resumes from the first unfinished stage and ends in the same state as an
uninterrupted run. Resuming re-checks the stored hash and the original consumed approval; it
never issues or accepts a new payload.
"""

# ruff: noqa: BLE001, TRY003

from __future__ import annotations

import hashlib
import json
import time
from contextlib import contextmanager

import frappe

from huf.ai.deskai.app_builder import apply as applier
from huf.ai.deskai.contracts import VERSION, ContractError, user_message

DOCTYPE = "Huf DeskAI Build Run"
DURABLE_STAGE_THRESHOLD = 20  # ordinary briefs (~10 stages) keep the synchronous approval flow
STALE_SECONDS = 180
JOB = f"{__name__}.execute_build"


def blueprint_hash(blueprint: dict) -> str:
	return hashlib.sha256(json.dumps(blueprint, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def is_large(blueprint: dict) -> bool:
	return len(applier.build_stages(blueprint)) > DURABLE_STAGE_THRESHOLD


# --- persistence (replaceable in tests) ---------------------------------------------------
def _read(build_id: str) -> dict:
	row = frappe.db.get_value(DOCTYPE, build_id, "*", as_dict=True)
	if not row:
		raise ContractError("Build not found")
	row["blueprint"] = json.loads(row["blueprint"])
	row["stages"] = json.loads(row["stages"])
	return dict(row)


def _write(build_id: str, run: dict) -> None:
	values = {
		"status": run["status"],
		"heartbeat": str(run.get("heartbeat") or ""),
		"error": run.get("error") or "",
		"stages": json.dumps(run["stages"], separators=(",", ":")),
	}
	frappe.db.set_value(DOCTYPE, build_id, values, update_modified=True)


def _create(run: dict) -> str:
	doc = frappe.get_doc(
		{
			"doctype": DOCTYPE,
			**{k: run[k] for k in ("approval_id", "owner_user", "title", "blueprint_hash", "status")},
			"blueprint": json.dumps(run["blueprint"], separators=(",", ":")),
			"stages": json.dumps(run["stages"], separators=(",", ":")),
		}
	)
	doc.flags.deskai_server_write = True
	doc.insert(ignore_permissions=True)
	return doc.name


def _commit() -> None:
	frappe.db.commit()  # nosemgrep: huf-no-explicit-frappe-commit


@contextmanager
def _lock(build_id: str):
	cache = frappe.cache()
	with cache.lock(cache.make_key(f"huf-deskai-build-{build_id}"), timeout=600, blocking_timeout=5):
		yield


def _enqueue(build_id: str) -> None:
	frappe.enqueue(JOB, queue="long", build_id=build_id, enqueue_after_commit=True, timeout=3600)


# --- service ------------------------------------------------------------------------------
def start_build(blueprint: dict, approval_id: str) -> str:
	"""Snapshot the already-approved blueprint and queue it. Caller owns approval claiming."""
	applier.preflight(blueprint)
	stages = [{**s, "status": "pending", "result": None, "error": None} for s in applier.build_stages(blueprint)]
	build_id = _create(
		{
			"approval_id": approval_id,
			"owner_user": frappe.session.user,
			"title": blueprint["title"],
			"blueprint_hash": blueprint_hash(blueprint),
			"status": "Queued",
			"blueprint": blueprint,
			"stages": stages,
		}
	)
	_enqueue(build_id)
	return build_id


def execute_build(build_id: str) -> dict:
	"""Background job: run pending stages in order, committing after each."""
	with _lock(build_id):
		run = _read(build_id)
		if run["status"] in ("Completed", "Failed"):
			return _summary(run)
		if run["blueprint_hash"] != blueprint_hash(run["blueprint"]):
			raise ContractError("Stored blueprint no longer matches its approval")
		blueprint = run["blueprint"]  # validated at start; hash-bound, so not re-validated against its own output
		run["status"], run["error"] = "Running", ""
		for stage in run["stages"]:
			if stage["status"] == "running":  # interrupted mid-stage; stages are idempotent
				stage["status"] = "pending"
		for stage in run["stages"]:
			if stage["status"] == "done":
				continue
			stage["status"] = "running"
			run["heartbeat"] = int(time.time())
			_write(build_id, run)
			_commit()
			done = {s["key"]: s["result"] for s in run["stages"] if s["status"] == "done"}
			try:
				stage["result"] = applier.run_stage(blueprint, stage, done)
			except Exception as exc:
				stage["status"], stage["error"] = "failed", type(exc).__name__
				run["status"] = "Failed"
				run["error"] = f"Failed at {stage['key']} ({type(exc).__name__}: {str(exc)[:300]}); resume to retry"
				_write(build_id, run)
				_commit()
				return _summary(run)
			stage["status"], stage["error"] = "done", None
			run["heartbeat"] = int(time.time())
			_write(build_id, run)
			_commit()
		run["status"] = "Completed"
		_write(build_id, run)
		_commit()
		return _summary(run)


def resume_build(build_id: str, user: str | None = None) -> dict:
	"""Re-queue a failed or interrupted build against its original approval and snapshot."""
	run = _read(build_id)
	if user is not None and run["owner_user"] != user:
		raise ContractError("Build belongs to another user")
	if run["blueprint_hash"] != blueprint_hash(run["blueprint"]):
		raise ContractError("Stored blueprint no longer matches its approval")
	if run["status"] == "Completed":
		return _summary(run)
	if run["status"] == "Running" and time.time() - int(run.get("heartbeat") or 0) < STALE_SECONDS:
		raise ContractError("Build is still running")
	for stage in run["stages"]:
		if stage["status"] in ("failed", "running"):
			stage["status"] = "pending"
	run["status"], run["error"] = "Queued", ""
	_write(build_id, run)
	_enqueue(build_id)
	return _summary(run)


def _summary(run: dict) -> dict:
	stages = run["stages"]
	return {
		"status": run["status"],
		"title": run["title"],
		"error": run.get("error") or None,
		"done": sum(1 for s in stages if s["status"] == "done"),
		"total": len(stages),
		"stages": [{k: s[k] for k in ("key", "status", "error")} for s in stages],
	}


# --- whitelisted endpoints ----------------------------------------------------------------
def _authorize(build_id: str) -> dict:
	from huf.ai.deskai.app_builder.api import ACTION_KIND, _require_policy

	if frappe.session.user != "Administrator":
		frappe.throw("Only the Administrator can manage app builds", frappe.PermissionError)
	_require_policy(ACTION_KIND)
	run = _read(build_id)
	if run["owner_user"] != frappe.session.user:
		frappe.throw("Build belongs to another user", frappe.PermissionError)
	return run


@frappe.whitelist()
def get_app_build(build_id: str):
	return {"version": VERSION, "build_id": build_id, **_summary(_authorize(build_id))}


@frappe.whitelist(methods=["POST"])
def resume_app_build(build_id: str):
	run = _authorize(build_id)
	status = frappe.db.get_value("Huf DeskAI Action Approval", run["approval_id"], "status")
	if status != "Applied":
		frappe.throw("The build's approval is not in a resumable state", frappe.PermissionError)
	try:
		result = resume_build(build_id, frappe.session.user)
	except ContractError as exc:
		frappe.throw(user_message(exc), frappe.ValidationError)
	return {"version": VERSION, "build_id": build_id, **result}
