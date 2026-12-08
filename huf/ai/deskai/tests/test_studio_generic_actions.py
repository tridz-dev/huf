"""Generic Studio bindings and typed actions (any readable DocType, server-checked execution)."""

# ruff: noqa: S101

import json
from types import SimpleNamespace
from unittest.mock import Mock

import frappe
import pytest

if isinstance(frappe.whitelist, Mock):
	frappe.whitelist = lambda **kwargs: lambda function: function

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring import generic_actions, validator
from huf.ai.deskai.studio_authoring.plan import compile_typed_plan, validate_plan


def _field(name, fieldtype="Data", options=None, **extra):
	return SimpleNamespace(fieldname=name, fieldtype=fieldtype, options=options, label=name.title(), **{"reqd": 0, "read_only": 0, **extra})


FIELDS = {
	"ToDo": [_field("description", "Text"), _field("status", "Select", "Open\nClosed\nCancelled"), _field("priority", "Select", "Low\nMedium\nHigh"), _field("date", "Date"), _field("computed", "Data", read_only=1)],
}


def _frappe_mock(perms=("read", "write", "create")):
	return SimpleNamespace(
		db=SimpleNamespace(exists=lambda doctype, name: name in FIELDS or name == "User"),
		has_permission=lambda doctype, permission, **kw: permission in perms,
		get_meta=lambda doctype: SimpleNamespace(fields=FIELDS[doctype], istable=0),
	)


@pytest.fixture(autouse=True)
def _patch(monkeypatch):
	monkeypatch.setattr(validator, "frappe", _frappe_mock())
	monkeypatch.setattr(validator, "_permitted_fields", lambda doctype: {f.fieldname for f in FIELDS[doctype]})


def _plan(actions, layout=None):
	return {
		"version": 2,
		"app": {"title": "Tasks", "slug": "tasks", "show_on_desktop": True},
		"pages": [{"id": "home", "title": "Tasks", "route": "/", "guest_access": False, "layout": layout or [
			{"kind": "page_header", "title": "Tasks", "primary_action": {"action": "add_task"}},
			{"kind": "data_table", "binding": "todos", "columns": [{"field": "description", "label": "Task"}, {"field": "status", "label": "Status", "kind": "badge"}], "row_action": "close_task"},
		]}],
		"bindings": [{"id": "todos", "kind": "document_list", "doctype": "ToDo", "fields": ["description", "status"], "filters": [], "sort": {"field": "description", "order": "ASC"}, "limit": 20}],
		"actions": actions,
	}


ADD = {"id": "add_task", "kind": "create_doc", "doctype": "ToDo", "fields": ["description", "priority"], "defaults": {"status": "Open"}}
CLOSE = {"id": "close_task", "kind": "transition", "doctype": "ToDo", "field": "status", "to": "Closed", "from": ["Open"]}


def test_arbitrary_doctype_binding_and_generic_actions_validate_and_compile(monkeypatch):
	monkeypatch.setattr(frappe, "get_meta", lambda doctype: SimpleNamespace(get_field=lambda n: next(f for f in FIELDS[doctype] if f.fieldname == n)), raising=False)
	plan = validate_plan(_plan([ADD, CLOSE]))
	assert plan["bindings"][0]["doctype"] == "ToDo"
	assert plan["actions"][1]["from"] == ["Open"] and plan["actions"][0]["defaults"] == {"status": "Open"}
	assert validate_plan(plan) == plan  # normalized output re-validates at confirm time
	monkeypatch.setattr(generic_actions, "frappe", frappe)
	page = compile_typed_plan(plan)[0]
	dump = json.dumps(page["blocks"])
	assert "huf_generic_actions" in dump and "huf_lending_controls" not in dump
	assert "dataItem.status !== 'Closed'" in dump


def test_denylisted_doctype_binding_refused():
	plan = _plan([ADD, CLOSE])
	plan["bindings"][0]["doctype"] = "User"
	with pytest.raises(ContractError, match="unavailable"):
		validate_plan(plan)


@pytest.mark.parametrize("mutate, message", [
	(lambda a: a[0].update(fields=["owner_secret"]), "not writable"),
	(lambda a: a[0].update(fields=["computed"]), "not writable"),
	(lambda a: a[1].update(to="Archived"), "options"),
	(lambda a: a[1].update(field="description"), "Select"),
	(lambda a: a[0].update(id="issue_book"), "not allowed"),
	(lambda a: a[0].update(method="frappe.client.delete"), "exactly these fields"),
])
def test_generic_action_validation_refusals(mutate, message):
	actions = [dict(ADD), dict(CLOSE)]
	mutate(actions)
	with pytest.raises(ContractError, match=message):
		validate_plan(_plan(actions))


def test_row_action_field_must_be_in_binding():
	plan = _plan([ADD, CLOSE])
	plan["bindings"][0]["fields"] = ["description"]
	plan["pages"][0]["layout"][1]["columns"] = [{"field": "description", "label": "Task"}]
	with pytest.raises(ContractError, match="include the field"):
		validate_plan(plan)


# --- execution -------------------------------------------------------------

class Doc(SimpleNamespace):
	def check_permission(self, ptype):
		if ptype not in self.allowed:
			raise PermissionError(ptype)

	def set(self, k, v):
		setattr(self, k, v)

	def get(self, k):
		return getattr(self, k, None)


@pytest.fixture
def server(monkeypatch):
	specs = {f"huf_studio_action:tasks:{a['id']}": json.dumps({**a, "label": "x"}) for a in [
		{**ADD, "defaults": {"status": "Open"}},
		{**CLOSE},
		{"id": "reopen", "kind": "set_field", "doctype": "ToDo", "field": "status", "value": "Open"},
	]}
	doc = Doc(name="TODO-1", status="Open", allowed={"write"}, save=Mock(), insert=Mock())
	created = []

	def get_doc(*args, **kwargs):
		if isinstance(args[0], dict):
			d = Doc(name="TODO-2", allowed={"create"}, insert=Mock(), **args[0])
			created.append(d)
			return d
		return doc

	fake = SimpleNamespace(
		db=SimpleNamespace(get_default=lambda key: specs.get(key)),
		get_doc=get_doc,
		has_permission=Mock(return_value=True),
		throw=Mock(side_effect=lambda msg, exc=Exception: (_ for _ in ()).throw(exc(msg))),
		PermissionError=PermissionError,
		ValidationError=ValueError,
	)
	monkeypatch.setattr(generic_actions, "frappe", fake)
	return SimpleNamespace(doc=doc, created=created, frappe=fake)


def test_run_transition_and_set_field(server):
	assert generic_actions.run_action("tasks", "close_task", name="TODO-1")["status"] == "Closed"
	server.doc.save.assert_called_once()
	assert generic_actions.run_action("tasks", "reopen", name="TODO-1")["status"] == "Open"


def test_transition_from_state_enforced(server):
	server.doc.status = "Cancelled"
	with pytest.raises(ValueError, match="cannot move"):
		generic_actions.run_action("tasks", "close_task", name="TODO-1")


def test_create_doc_uses_defaults_and_declared_fields_only(server):
	assert generic_actions.run_action("tasks", "add_task", values={"description": "x"})["name"] == "TODO-2"
	assert server.created[0].status == "Open"
	with pytest.raises(PermissionError, match="not part of the approved action"):
		generic_actions.run_action("tasks", "add_task", values={"description": "x", "owner": "Administrator"})
	with pytest.raises(PermissionError, match="not part of the approved action"):
		generic_actions.run_action("tasks", "add_task", values={"status": "Closed"})


def test_unapproved_action_and_row_values_refused(server):
	with pytest.raises(PermissionError, match="approved plan"):
		generic_actions.run_action("tasks", "delete_everything", name="TODO-1")
	with pytest.raises(ValueError, match="no values"):
		generic_actions.run_action("tasks", "close_task", name="TODO-1", values={"status": "Cancelled"})


def test_permission_refused_per_doc(server):
	server.doc.allowed = set()
	with pytest.raises(PermissionError):
		generic_actions.run_action("tasks", "close_task", name="TODO-1")
	server.doc.save.assert_not_called()
	server.frappe.has_permission.side_effect = PermissionError("create")
	with pytest.raises(PermissionError):
		generic_actions.run_action("tasks", "add_task", values={"description": "x"})
