"""get_build_result: lists built artefacts, hides plumbing stages, owner-only."""

# ruff: noqa: S101

from types import SimpleNamespace
from unittest.mock import Mock

import frappe
import pytest

if isinstance(frappe.whitelist, Mock):
	frappe.whitelist = lambda **kwargs: lambda function: function

from huf.ai.deskai.app_builder import build_result


def run(status="Completed", **kw):
	stages = [
		{"key": "module", "kind": "module", "name": "Clinic", "status": "done"},
		{"key": "doctype:Patient", "kind": "doctype", "name": "Patient", "status": "done"},
		{"key": "report:Visits", "kind": "report", "name": "Visits", "status": kw.get("report", "done")},
		{"key": "home:block", "kind": "home_block", "name": "block", "status": "done"},
		{"key": "workspace", "kind": "workspace", "name": "Clinic", "status": "done"},
		{"key": "landing", "kind": "landing", "name": "Staff", "status": "done"},
	]
	return {
		"status": status,
		"title": "Clinic",
		"error": kw.get("error"),
		"stages": stages,
		"blueprint": {"reports": [{"name": "Visits", "filters": []}]},
	}


def test_artefacts_hide_plumbing_stages():
	result = build_result.build_result(run())
	assert [(a["kind"], a["name"]) for a in result["artefacts"]] == [
		("doctype", "Patient"),
		("report", "Visits"),
		("workspace", "Clinic"),
	]
	assert (result["done"], result["total"], result["status"]) == (6, 6, "Completed")


def test_failed_build_reports_unfinished_artefacts_and_error():
	result = build_result.build_result(run("Failed", report="failed", error="Failed at report:Visits"))
	assert result["error"].startswith("Failed at")
	assert result["done"] == 5
	assert next(a for a in result["artefacts"] if a["name"] == "Visits")["status"] == "failed"


def test_get_build_result_uses_owner_gate(monkeypatch):
	monkeypatch.setattr(build_result, "frappe", SimpleNamespace(session=SimpleNamespace(user="a@x.test"), whitelist=frappe.whitelist, PermissionError=PermissionError))
	monkeypatch.setattr(build_result, "_", lambda m: m, raising=False)
	seen = []
	monkeypatch.setattr(build_result.build_runs, "_authorize", lambda b: seen.append(b) or run())
	out = build_result.get_build_result("b1")
	assert seen == ["b1"] and out["build_id"] == "b1" and out["artefacts"]


def test_guest_is_refused(monkeypatch):
	monkeypatch.setattr(build_result, "frappe", SimpleNamespace(session=SimpleNamespace(user="Guest"), PermissionError=PermissionError))
	monkeypatch.setattr(build_result, "require_permission", lambda ok, msg="": (_ for _ in ()).throw(PermissionError(msg)) if not ok else None)
	with pytest.raises(PermissionError):
		build_result.get_build_result("b1")
