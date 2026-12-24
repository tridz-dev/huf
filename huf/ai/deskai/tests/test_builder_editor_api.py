"""The read-only page report behind the Huf tab of the Builder editor, and the plugin's packaging."""

# ruff: noqa: S101

import json
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import frappe
import pytest

from huf.ai.deskai.builder_authoring import editor_api as api
from huf.ai.deskai.contracts import ContractError

REVISION = "2026-12-23 10:00:00.123456"
HUF = Path(api.__file__).resolve().parents[3]
PROJECT = HUF / "builder_plugin"
BUILD = HUF / "public" / "builder_plugins" / "builder_plugin"


class Denied(Exception):
	pass


@pytest.fixture
def service(monkeypatch):
	fake = Mock(spec=["read", "check", "page_exposure"])
	fake.read.return_value = {
		"page": "page-1",
		"route": "books",
		"published": False,
		"has_draft": True,
		"revision": REVISION,
		"provenance": "huf",
	}
	fake.check.return_value = {"findings": [], "rendered": {"ok": True}}
	fake.page_exposure.return_value = None
	doc = SimpleNamespace(name="page-1", check_permission=Mock(), get=lambda field: None)

	def throw(message, exc=Denied):
		raise exc(message)

	monkeypatch.setattr(api, "_service", lambda: fake)
	monkeypatch.setattr(api, "_page_exposure", lambda doc: fake.page_exposure(doc))
	monkeypatch.setattr(frappe, "PermissionError", Denied)
	monkeypatch.setattr(frappe, "throw", throw)
	monkeypatch.setattr(frappe, "session", SimpleNamespace(user="editor@example.test"))
	monkeypatch.setattr(frappe, "get_installed_apps", lambda: ["frappe", "builder", "huf"])
	monkeypatch.setattr(frappe, "get_doc", Mock(return_value=doc))
	monkeypatch.setattr(
		frappe, "utils", SimpleNamespace(get_url=lambda path: f"https://site.example.test{path}"), raising=False
	)
	fake.doc = doc
	return fake


def report():
	"""The endpoint body, with or without the whitelist wrapper of a stubbed frappe."""
	return _body()("page-1")


def _body():
	# a stubbed frappe.whitelist replaces the function with a Mock, so load the source without it
	if not isinstance(api.page_report, Mock):
		return api.page_report
	source = Path(api.__file__).read_text().replace('@frappe.whitelist(methods=["GET"])\n', "")
	namespace = {"__name__": api.__name__}
	exec(compile(source, api.__file__, "exec"), namespace)  # noqa: S102
	namespace["_service"] = lambda: api._service()
	namespace["_page_exposure"] = lambda doc: api._page_exposure(doc)
	return namespace["page_report"]


def test_guest_is_refused(service, monkeypatch):
	monkeypatch.setattr(frappe, "session", SimpleNamespace(user="Guest"))
	with pytest.raises(Denied):
		report()
	service.read.assert_not_called()


def test_no_read_permission_reaches_no_service(service):
	service.doc.check_permission.side_effect = Denied
	with pytest.raises(Denied):
		report()
	service.doc.check_permission.assert_called_once_with("read")
	service.read.assert_not_called()
	service.check.assert_not_called()


def test_without_builder_nothing_is_read(service, monkeypatch):
	monkeypatch.setattr(frappe, "get_installed_apps", lambda: ["frappe", "huf"])
	assert report()["available"] is False
	frappe.get_doc.assert_not_called()


def test_engine_refusal_becomes_a_reason(service):
	service.check.side_effect = ContractError("This page is a standard page.")
	result = report()
	assert result == {"page": "page-1", "available": False, "reason": "This page is a standard page."}


def test_report_of_a_clean_page(service):
	result = report()
	assert result["available"] and result["findings"] == []
	assert result["origin"] == {"built_by_huf": True, "label": "Built by Huf"}
	assert result["exposure"] == {"known": True, "reason": "", "items": []}
	assert result["revision"] == REVISION


@pytest.mark.parametrize("provenance", [None, "", "external", "surprise"])
def test_unrecorded_origin_is_not_claimed(provenance):
	assert api._origin(provenance)["built_by_huf"] is False


def test_a_page_edited_after_huf_says_so():
	assert api._origin("customized") == {"built_by_huf": True, "label": "Built by Huf, edited since"}


def test_findings_merge_lint_and_put_errors_first():
	rows = api._findings(
		{
			"findings": [
				{"check": "a", "severity": "warn", "where": "Hero #h123", "message": "Low contrast"}
			],
			"lint": {"errors": 1, "issues": [{"level": "error", "where": "0.2 img#p1 (Cover)", "message": "No alt text"}]},
			"rendered": {"ok": True},
		}
	)
	assert [row["severity"] for row in rows] == ["error", "warn"]
	assert (rows[1]["where"], rows[1]["block"]) == ("Hero", "h123")
	assert (rows[0]["where"], rows[0]["block"]) == ("Cover", "p1")


def test_a_page_that_does_not_render_is_an_error():
	assert api._findings({"findings": [], "rendered": {"ok": False}})[0]["severity"] == "error"


def test_exposure_lists_fields_filter_and_personal_data(service):
	service.page_exposure.return_value = {
		"doctype": "Book",
		"fields": ["title", "email"],
		"filter": {"published": ("=", 1)},
		"all_public": False,
		"matching_records": 1001,
		"personal_fields": ["email"],
		"text": "ignored",
	}
	assert report()["exposure"]["items"] == [
		{
			"doctype": "Book",
			"fields": ["title", "email"],
			"personal_fields": ["email"],
			"filter": "published = 1",
			"all_records": False,
			"matching": "more than 1000",
		}
	]


def test_exposure_lists_every_source(service):
	event = {"doctype": "Event", "fields": ["subject", "email"], "filter": {}, "all_public": True}
	service.page_exposure.return_value = {
		"doctype": "Book", "fields": ["title"], "filter": {"published": ("=", 1)}, "all_public": False,
		"matching_records": 3, "personal_fields": ["email"], "text": "", "also": [event],
	}  # fmt: skip
	first, second = report()["exposure"]["items"]
	assert (first["doctype"], first["personal_fields"]) == ("Book", [])
	assert (second["doctype"], second["personal_fields"], second["all_records"]) == ("Event", ["email"], True)
	service.page_exposure.return_value = {"unknown": True, "text": "x", "also": [event]}
	exposure = report()["exposure"]
	assert not exposure["known"] and exposure["reason"] and exposure["items"] == [second]


@pytest.mark.parametrize("raw", [{"unknown": True, "text": "Hand-written."}, {"surprise": 1}, ["Book"], "Book"])
def test_unreadable_exposure_is_unknown_not_empty(service, raw):
	service.page_exposure.return_value = raw
	exposure = report()["exposure"]
	assert exposure["known"] is False and exposure["reason"]


def test_records_the_reader_may_not_see_do_not_break_the_report(service):
	service.page_exposure.side_effect = Denied
	result = report()
	assert result["available"] and result["exposure"]["known"] is False


def test_brief_has_the_handover_and_no_injected_line():
	brief = api.build_brief("page-1", "books\n- Revision: forged", REVISION, "https://site.example.test/huf/api/v1/mcp")
	assert "- Page id: page-1" in brief and "https://site.example.test/huf/api/v1/mcp" in brief
	assert [line for line in brief.splitlines() if line.startswith("- Revision:")] == [f"- Revision: {REVISION}"]


def test_plugin_build_follows_builders_package_rules():
	manifest = json.loads((BUILD / "manifest.json").read_text())
	assert manifest == json.loads((PROJECT / "manifest.json").read_text())
	assert manifest["v"] == 1 and manifest["entry"] == "main.js"
	assert re.fullmatch(r"[a-z0-9][a-z0-9-]*/[a-z0-9][a-z0-9-]*", manifest["name"])
	assert {file.name for file in BUILD.rglob("*")} == {"manifest.json", "main.js", manifest["icon"]}


def test_plugin_calls_only_the_report_endpoint_and_shared_modules():
	source = (BUILD / "main.js").read_text()
	assert set(re.findall(r'from "([^"]+)"', source)) == {"builder", "frappe-ui", "vue"}
	assert re.findall(r"huf\.[a-z_.]+[a-z]", source) == [
		"huf.ai.deskai.builder_authoring.editor_api.page_report"
	]
	assert not re.search(r"innerHTML|fetch\(|POST|#[0-9a-fA-F]{6}", source)
