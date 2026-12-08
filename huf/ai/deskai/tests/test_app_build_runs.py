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
			"doctypes": [doctype("Book"), doctype("Loan"), doctype("Member"), doctype("Fine")],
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
	world.runs["b1"]["status"], world.runs["b1"]["heartbeat"] = "Running", 2**31
	with pytest.raises(ContractError, match="still running"):
		build_runs.resume_build("b1", "Administrator")
	world.runs["b1"]["blueprint"]["role"] = "Other"
	with pytest.raises(ContractError, match="no longer matches"):
		build_runs.resume_build("b1", "Administrator")
