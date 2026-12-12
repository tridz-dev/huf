"""Durable staged app builds: interruption, resume and idempotence (bench-less)."""

# ruff: noqa: S101

import copy
from types import SimpleNamespace

import pytest

from huf.ai.deskai.app_builder import apply, build_runs, validation
from huf.ai.deskai.contracts import ContractError


class Interrupt(BaseException):
	"""Simulates the worker dying mid-run (not caught by the runner)."""


class Doc(dict):
	def __init__(self, values, store):
		super().__init__(values)
		self.store = store
		self.name = values.get("name") or values.get("report_name") or values.get("label") or values.get("module_name")

	def insert(self):
		key = (self["doctype"], self.name)
		self.store.inserts.append(key)
		self.store.existing.add(key)
		return self

	def save(self):
		self.store.inserts.append(("save", self["doctype"], self.name))


@pytest.fixture
def world(monkeypatch):
	state = SimpleNamespace(existing={("Role", "Staff")}, inserts=[], runs={}, fail_at=None, jobs=[])
	db = SimpleNamespace(
		exists=lambda doctype, name=None: (doctype, name) in state.existing,
		get_value=lambda doctype, name, field: (1, None) if isinstance(field, list) else int(field == "desk_access"),
		set_value=lambda *a: None,
		table_exists=lambda *_: True,
	)
	stub = SimpleNamespace(
		db=db,
		has_permission=lambda *a, **k: True,
		get_doc=lambda values: Doc(values, state),
		clear_cache=lambda **k: None,
		session=SimpleNamespace(user="Administrator"),
		logger=lambda *a, **k: SimpleNamespace(warning=lambda *a, **k: None),
	)
	for module in (validation, apply):
		monkeypatch.setattr(module, "frappe", stub)
	monkeypatch.setattr(apply, "_require_builder", lambda: None)
	real = apply.run_stage

	def run_stage(blueprint, stage, done):
		if state.fail_at == stage["key"]:
			raise Interrupt
		return real(blueprint, stage, done)

	monkeypatch.setattr(build_runs.applier, "run_stage", run_stage)
	monkeypatch.setattr(build_runs, "_read", lambda i: copy.deepcopy(state.runs[i]))
	monkeypatch.setattr(build_runs, "_write", lambda i, r: state.runs[i].update(copy.deepcopy(r)))
	monkeypatch.setattr(build_runs, "_commit", lambda: None)
	monkeypatch.setattr(build_runs, "_enqueue", lambda i: state.jobs.append(i))
	monkeypatch.setattr(build_runs, "frappe", stub)
	monkeypatch.setattr(build_runs, "DURABLE_STAGE_THRESHOLD", 8)

	def create(run):
		state.runs["b1"] = copy.deepcopy(run)
		return "b1"

	monkeypatch.setattr(build_runs, "_create", create)
	import contextlib

	monkeypatch.setattr(build_runs, "_lock", lambda i: contextlib.nullcontext())
	return state


def _blueprint():
	def doctype(name):
		return {
			"name": name,
			"fields": [
				{"fieldname": "title", "label": "Title", "fieldtype": "Data", "required": True, "in_list_view": True}
			],
		}

	return validation.validate_blueprint(
		{
			"title": "Library Desk",
			"role": "Staff",
			"doctypes": [doctype("Book"), doctype("Loan"), doctype("Member"), doctype("Fine"), doctype("Shelf")],
			"reports": [{"name": "Open Loans", "doctype": "Loan", "columns": ["title"], "filters": []}],
			"home": {"primary": {"label": "New loan", "doctype": "Loan", "open": "new"}, "counts": [{"label": "Books", "doctype": "Book"}]},
		}
	)


def _fresh():
	return build_runs.start_build(_blueprint(), "appr-1")


def _run_clean(world):
	_fresh()
	build_runs.execute_build("b1")
	return sorted(world.existing), sorted(map(str, world.inserts)), world.runs["b1"]["status"]


def test_large_blueprint_uses_durable_path_and_small_does_not(world):
	assert build_runs.is_large(_blueprint())
	small = copy.deepcopy(_blueprint())
	small["doctypes"] = small["doctypes"][:1]
	small["reports"], small.pop("home")
	assert not build_runs.is_large(small)


def test_interrupt_after_stage_k_then_resume_equals_uninterrupted(world):
	clean_existing, clean_inserts, status = _run_clean(world)
	assert status == "Completed"
	keys = [s["key"] for s in world.runs["b1"]["stages"]]
	for k in range(1, len(keys)):
		world.existing.clear(), world.inserts.clear(), world.runs.clear(), world.jobs.clear()
		world.existing.add(("Role", "Staff"))
		_fresh()
		world.fail_at = keys[k]
		with pytest.raises(Interrupt):
			build_runs.execute_build("b1")
		assert world.runs["b1"]["status"] == "Running"
		assert [s["status"] for s in world.runs["b1"]["stages"]][:k] == ["done"] * k
		world.runs["b1"]["heartbeat"] = 0  # worker is gone: heartbeat is stale
		world.fail_at = None
		build_runs.resume_build("b1", "Administrator")
		build_runs.execute_build("b1")
		assert sorted(world.existing) == clean_existing
		assert sorted(map(str, world.inserts)) == clean_inserts
		assert world.runs["b1"]["status"] == "Completed"


def test_resume_skips_artifacts_created_before_the_crash(world):
	_fresh()
	world.existing.add(("DocType", "Book"))  # DDL landed, stage never recorded
	build_runs.execute_build("b1")
	assert world.inserts.count(("DocType", "Book")) == 0
	assert ("DocType", "Loan") in world.existing


def test_failed_stage_is_reported_and_resumable(world, monkeypatch):
	_fresh()
	real = build_runs.applier.run_stage

	def boom(bp, stage, done):
		if stage["key"] == "report:Open Loans":
			raise ValueError("x")
		return real(bp, stage, done)

	monkeypatch.setattr(build_runs.applier, "run_stage", boom)
	summary = build_runs.execute_build("b1")
	assert summary["status"] == "Failed" and "report:Open Loans" in summary["error"]
	monkeypatch.setattr(build_runs.applier, "run_stage", real)
	build_runs.resume_build("b1", "Administrator")
	assert build_runs.execute_build("b1")["status"] == "Completed"


def test_resume_refuses_other_owner_running_and_tampered_snapshot(world):
	_fresh()
	build_runs.execute_build("b1")
	with pytest.raises(ContractError):
		build_runs.resume_build("b1", "someone@else")
	world.runs["b1"]["blueprint"]["role"] = "Other"
	with pytest.raises(ContractError, match="no longer matches"):
		build_runs.resume_build("b1", "Administrator")


def test_resume_refuses_while_job_holds_lock_and_second_job_exits_cleanly(world, monkeypatch):
	import contextlib

	from redis.exceptions import LockError

	_fresh()
	world.jobs.clear()

	@contextlib.contextmanager
	def held(_id):
		raise LockError("held")
		yield

	monkeypatch.setattr(build_runs, "_lock", held)
	world.runs["b1"]["status"], world.runs["b1"]["heartbeat"] = "Running", 0  # stale heartbeat, live lock
	with pytest.raises(ContractError, match="still running"):
		build_runs.resume_build("b1", "Administrator")
	assert world.runs["b1"]["status"] == "Running" and world.jobs == []
	assert build_runs.execute_build("b1")["status"] == "Locked"


def test_resume_with_free_lock_requeues_stale_running_build(world):
	_fresh()
	world.jobs.clear()
	world.runs["b1"]["status"], world.runs["b1"]["heartbeat"] = "Running", 2**31
	assert build_runs.resume_build("b1", "Administrator")["status"] == "Queued"
	assert world.jobs == ["b1"]


def _auth_world(world, monkeypatch, approval):
	_fresh()
	frappe = build_runs.frappe
	frappe.db.get_value = lambda dt, name, field, as_dict=False: approval
	frappe.throw = lambda msg, exc=None: (_ for _ in ()).throw(exc(msg))
	frappe.PermissionError = PermissionError
	monkeypatch.setattr(build_runs.applier, "_require_builder", lambda: None)
	import huf.ai.deskai.app_builder.api as api

	monkeypatch.setattr(api, "_require_policy", lambda *a: None)
	monkeypatch.setattr(build_runs, "_read", lambda i: copy.deepcopy(world.runs[i]))
	world.runs["b1"]["status"] = "Failed"


def test_resume_requires_approval_hash_to_match_run_blueprint(world, monkeypatch):
	from huf.ai.deskai.action_policy import hash_arguments

	good = {"status": "Applied", "arguments_hash": hash_arguments({"blueprint": _blueprint()})}
	_auth_world(world, monkeypatch, good)
	assert build_runs.resume_app_build("b1")["status"] == "Queued"
	world.runs["b1"]["status"] = "Failed"
	build_runs.frappe.db.get_value = lambda *a, **k: {"status": "Applied", "arguments_hash": "x" * 64}
	with pytest.raises(PermissionError, match="no longer matches"):
		build_runs.resume_app_build("b1")
	build_runs.frappe.db.get_value = lambda *a, **k: {"status": "Claimed", "arguments_hash": good["arguments_hash"]}
	with pytest.raises(PermissionError, match="not in a resumable"):
		build_runs.resume_app_build("b1")


def test_authorize_uses_builder_gate(world, monkeypatch):
	_auth_world(world, monkeypatch, {})

	def deny():
		raise PermissionError("Administrator permission is required")

	monkeypatch.setattr(build_runs.applier, "_require_builder", deny)
	with pytest.raises(PermissionError):
		build_runs.get_app_build("b1")
