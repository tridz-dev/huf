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
	"""Single-writer lock shared by the job and resume. Held for the whole job, so a held lock
	means a live worker whatever the heartbeat says (the TTL only covers a dead worker)."""
	with held_lock(f"huf-deskai-build-{build_id}", timeout=3600):
		yield


def _lock_error():
	from redis.exceptions import LockError

	return LockError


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
	try:
		with _lock(build_id):
			return _execute_locked(build_id)
	except _lock_error():
		frappe.logger("huf_deskai").warning("build %s: another job holds the lock; exiting", build_id)
		return {"status": "Locked", "error": "Another job is running this build"}


def _execute_locked(build_id: str) -> dict:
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
	"""Re-queue a failed or interrupted build against its original approval and snapshot.

	Takes the job's lock: if a job holds it the build is live and resume refuses."""
	try:
		with _lock(build_id):
			return _resume_locked(build_id, user)
	except _lock_error() as exc:
		raise ContractError("Build is still running") from exc


def _resume_locked(build_id: str, user: str | None) -> dict:
	run = _read(build_id)
	if user is not None and run["owner_user"] != user:
		raise ContractError("Build belongs to another user")
	if run["blueprint_hash"] != blueprint_hash(run["blueprint"]):
		raise ContractError("Stored blueprint no longer matches its approval")
	if run["status"] == "Completed":
		return _summary(run)
	for stage in run["stages"]:
		if stage["status"] in ("failed", "running"):
			stage["status"] = "pending"
	run["status"], run["error"] = "Queued", ""
	_write(build_id, run)
	_commit()  # visible before the lock is released and the job starts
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

	# Administrator-only is intentional (builds create DocTypes); same gate as apply_blueprint.
	applier._require_builder()
	_require_policy(ACTION_KIND)
	run = _read(build_id)
	if run["owner_user"] != frappe.session.user:
		frappe.throw("Build belongs to another user", frappe.PermissionError)
	return run


def _require_original_approval(run: dict) -> None:
	from huf.ai.deskai.action_policy import hash_arguments

	row = frappe.db.get_value(
		"Huf DeskAI Action Approval", run["approval_id"], ["status", "arguments_hash"], as_dict=True
	)
	if not row or row["status"] != "Applied":
		frappe.throw("The build's approval is not in a resumable state", frappe.PermissionError)
	if row["arguments_hash"] != hash_arguments({"blueprint": run["blueprint"]}):
		frappe.throw("The build no longer matches its approval", frappe.PermissionError)


@frappe.whitelist()
def get_app_build(build_id: str):
	return {"version": VERSION, "build_id": build_id, **_summary(_authorize(build_id))}


@frappe.whitelist(methods=["POST"])
def resume_app_build(build_id: str):
	run = _authorize(build_id)
	_require_original_approval(run)
	try:
		result = resume_build(build_id, frappe.session.user)
	except ContractError as exc:
		frappe.throw(user_message(exc), frappe.ValidationError)
	return {"version": VERSION, "build_id": build_id, **result}


@contextmanager
def held_lock(name: str, timeout: int, blocking_timeout: int = 5):
	"""Redis lock for app builds that tolerates the cache being cleared while it is held.

	Creating DocTypes clears the site cache, which deletes this lock's key; releasing it then raised
	LockNotOwnedError (HTTP 500) although the work was done and committed. One-time approval claims, not
	this lock, prevent a second apply, so a lost lock at release is not an error."""
	from redis.exceptions import LockError

	cache = frappe.cache()
	lock = cache.lock(cache.make_key(name), timeout=timeout, blocking_timeout=blocking_timeout)
	if not lock.acquire():
		raise LockError("another app build holds the lock")
	try:
		yield lock
	finally:
		try:
			lock.release()
		except LockError:
			pass
