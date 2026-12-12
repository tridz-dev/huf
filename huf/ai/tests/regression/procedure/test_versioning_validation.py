# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Version numbering/fingerprints and the validation-harness endpoint's permission use (R4 #6, #8)."""

from __future__ import annotations

import types

import frappe
import pytest

from huf.ai.procedure import validation_api
from huf.ai.procedure.versioning import (
	ProcedureTamperError,
	compute_fingerprint,
	extract_contract_fields,
	verify_fingerprint,
)
from huf.huf.doctype.agent_procedure import agent_procedure as ap_mod

from ._fakes import ThrowError, block_network, install_db, install_throw


@pytest.fixture(autouse=True)
def _env(monkeypatch):
	block_network(monkeypatch)
	install_throw(monkeypatch)
	monkeypatch.setattr(ap_mod, "_", lambda m, *a, **k: m)
	monkeypatch.setattr(validation_api, "_", lambda m, *a, **k: m)


def _doc(**kw):
	d = ap_mod.AgentProcedure.__new__(ap_mod.AgentProcedure)
	d.__dict__.update(dict(procedure_id="p", version=None), **kw)
	return d


# -- version numbering -----------------------------------------------------------------------


@pytest.mark.parametrize("rows,expected", [([(None,)], 1), ([], 1), ([(0,)], 1), ([(3,)], 4), ([(7,)], 8)])
def test_next_version_is_max_plus_one(monkeypatch, rows, expected):
	install_db(monkeypatch, sql=lambda *a, **k: rows)
	assert ap_mod._next_version("p") == expected


def test_next_version_scopes_query_to_procedure_id(monkeypatch):
	seen = {}
	install_db(monkeypatch, sql=lambda q, params=None, **k: seen.update(q=q, p=params) or [(1,)])
	ap_mod._next_version("my-proc")
	assert seen["p"] == ("my-proc",) and "procedure_id" in seen["q"]


def test_autoname_allocates_next_version_and_builds_name(monkeypatch):
	install_db(monkeypatch, sql=lambda *a, **k: [(2,)])
	d = _doc()
	d.autoname()
	assert (d.version, d.name) == (3, "p-v3")


def test_autoname_keeps_explicit_version(monkeypatch):
	install_db(monkeypatch, sql=lambda *a, **k: pytest.fail("must not allocate"))
	d = _doc(version=9)
	d.autoname()
	assert d.name == "p-v9"


def test_autoname_requires_procedure_id():
	with pytest.raises(ThrowError):
		_doc(procedure_id="").autoname()


def test_two_inserts_racing_get_same_number_and_same_pk(monkeypatch):
	"""Documents the unlocked max+1: both racers compute the same name (PK collision decides)."""
	install_db(monkeypatch, sql=lambda *a, **k: [(1,)])
	a, b = _doc(), _doc()
	a.autoname()
	b.autoname()
	assert a.name == b.name == "p-v2"


@pytest.mark.xfail(strict=True, reason="BUG R4#8: _next_version is unlocked max+1; loser of a race gets a raw PK error")
def test_concurrent_version_allocation_yields_distinct_numbers(monkeypatch):
	install_db(monkeypatch, sql=lambda *a, **k: [(1,)])
	a, b = _doc(), _doc()
	a.autoname()
	b.autoname()
	assert a.name != b.name


def test_rename_is_always_refused():
	with pytest.raises(ThrowError):
		_doc().before_rename("p-v1", "q-v1")


# -- fingerprints ----------------------------------------------------------------------------


def test_fingerprint_is_order_independent_and_content_sensitive():
	a = {"entry": "n", "nodes": [{"id": "n", "type": "output"}]}
	b = {"nodes": [{"type": "output", "id": "n"}], "entry": "n"}
	assert compute_fingerprint(a) == compute_fingerprint(b)
	assert compute_fingerprint(a) != compute_fingerprint({**a, "entry": "m"})


def test_verify_fingerprint_detects_tamper_and_ignores_blank():
	d = {"entry": "n"}
	verify_fingerprint(d, compute_fingerprint(d))
	verify_fingerprint(d, "")  # legacy rows without a stored hash are not failed
	with pytest.raises(ProcedureTamperError):
		verify_fingerprint({"entry": "x"}, compute_fingerprint(d))


@pytest.mark.parametrize(
	"envelope,writes,ro", [({"write": []}, False, True), ({"write": ["ToDo"]}, True, False), ({}, False, True)]
)
def test_contract_fields_derive_read_only_from_write_envelope(envelope, writes, ro):
	got = extract_contract_fields({"contract": {"permission_envelope": envelope}})
	assert (got["contains_writes"], got["is_read_only"]) == (writes, ro)


# -- run_validation_harness ------------------------------------------------------------------


def _harness(monkeypatch, *, can_read=True, runs=(), proc=None):
	checks = []

	def has_permission(doctype, ptype=None, doc=None, **k):
		checks.append((doctype, ptype, doc))
		return can_read

	proc = proc or types.SimpleNamespace(name="P-v1", is_read_only=0, contains_writes=1)
	monkeypatch.setattr(frappe, "has_permission", has_permission)
	monkeypatch.setattr(frappe, "get_doc", lambda *a, **k: proc)
	monkeypatch.setattr(frappe, "get_all", lambda *a, **k: [types.SimpleNamespace(**r) for r in runs])
	return checks


def _run(status, name="R"):
	return dict(name=name, status=status, error=None, started_at=None, completed_at=None)


def test_harness_denied_without_read_permission(monkeypatch):
	_harness(monkeypatch, can_read=False)
	with pytest.raises(frappe.PermissionError):
		validation_api.run_validation_harness("P-v1")


def test_harness_never_approves_promotion_without_report(monkeypatch):
	_harness(monkeypatch, runs=[_run("Completed")] * 10)
	res = validation_api.run_validation_harness("P-v1")
	assert res["promotion"]["approved"] is False and res["promotion"]["reasons"]


def test_harness_maps_run_status_to_passed(monkeypatch):
	_harness(monkeypatch, runs=[_run("Completed", "A"), _run("Failed", "B"), _run("Cancelled", "C")])
	res = validation_api.run_validation_harness("P-v1")
	assert [(r["run_name"], r["passed"]) for r in res["runs"]] == [("A", True), ("B", False), ("C", False)]
	assert any("fewer than" in d for d in res["diagnostics"])


def test_harness_only_asks_for_terminal_runs_with_limit(monkeypatch):
	seen = {}
	_harness(monkeypatch)
	monkeypatch.setattr(frappe, "get_all", lambda dt, **k: seen.update(k) or [])
	validation_api.run_validation_harness("P-v1", runs="3")
	assert seen["limit_page_length"] == 3
	assert set(seen["filters"]["status"][1]) == {"Completed", "Failed", "Cancelled"}


@pytest.mark.xfail(strict=True, reason="BUG R4#6: harness checks type-level read only, never doc-level permission")
def test_harness_checks_document_level_permission(monkeypatch):
	checks = _harness(monkeypatch)
	validation_api.run_validation_harness("P-v1")
	assert any(doc is not None for _dt, _pt, doc in checks)


@pytest.mark.xfail(strict=True, reason="BUG R4#6: harness leaks runs/errors of procedures the caller cannot read")
def test_harness_denies_procedure_the_caller_cannot_read(monkeypatch):
	def has_permission(doctype, ptype=None, doc=None, **k):
		return doc is None  # type-level read ok, this specific procedure hidden

	_harness(monkeypatch, runs=[_run("Failed")])
	monkeypatch.setattr(frappe, "has_permission", has_permission)
	with pytest.raises((frappe.PermissionError, ThrowError)):
		validation_api.run_validation_harness("SYSTEM-v1")
