"""Exercise the Report Builder approval boundary, field stripping and Query Report rejection."""

# ruff: noqa: S101, TRY003

import json
from contextlib import nullcontext
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import frappe
import pytest

from huf.ai.deskai import report_action_api as api
from huf.ai.deskai.action_policy import assert_binding_matches, build_binding
from huf.ai.deskai.contracts import ContractError

ACTOR = "analyst@example.test"
SITE = "huf.example.test"
REVISION = "2026-12-01 12:00:00"
APPROVAL_ID = "x" * 43


def request(**overrides):
	args = {
		"report_name": "Open ToDos",
		"ref_doctype": "ToDo",
		"fields": ["name", "status", "secret_note"],
		"filters": [["status", "=", "Open"]],
		"order_by": {"field": "creation", "direction": "desc"},
		"page_length": 20,
	}
	args.update(overrides.pop("args", {}))
	action = {
		"version": 1,
		"kind": "report_builder_save",
		"target": {"doctype": "Report", "docname": args["report_name"]},
		"context_id": "ctx-1",
		"expected_revision": overrides.pop("revision", api.NEW_REVISION),
		"idempotency_key": "report-1",
		"args": args,
	}
	action.update(overrides)
	return {
		"version": 1,
		"context": {
			"version": 1,
			"context_id": "ctx-1",
			"site": SITE,
			"user": ACTOR,
			"route": "/app/report",
			"doctype": None,
			"docname": None,
			"modified": None,
		},
		"action": action,
	}


def existing_report(**changes):
	report = SimpleNamespace(
		name="Open ToDos",
		report_type="Report Builder",
		is_standard="No",
		ref_doctype="ToDo",
		owner=ACTOR,
		modified=REVISION,
	)
	report.__dict__.update(changes)
	return report


@pytest.fixture
def boundary(monkeypatch):
	state = SimpleNamespace(
		settings=SimpleNamespace(
			enabled=1,
			default_agent=None,
			allowed_actions='["report_builder_save"]',
			launcher_position="bottom-right",
			launcher_style="icon",
			voice_enabled=0,
			cutover_status="Suppression Verified",
			policy_generation=4,
		),
		report=None,
		perms={("Report", "create"), ("Report", "read"), ("Report", "write"), ("ToDo", "read")},
		permitted=["name", "status", "creation", "owner"],
		saved=[],
	)

	def throw(message, error):
		raise error(message)

	server = SimpleNamespace(
		session=SimpleNamespace(user=ACTOR),
		local=SimpleNamespace(
			site=SITE,
			request=SimpleNamespace(
				method="POST", path="/api/method/huf.ai.deskai.report_action_api.confirm_report_save"
			),
		),
		db=SimpleNamespace(
			get_value=Mock(),
			exists=lambda doctype, name=None: (
				bool(state.report) if doctype == "Report" else doctype == "DocType" or name in (None, "ToDo")
			),
		),
		get_doc=lambda doctype, name=None, for_update=False: (
			state.settings if doctype == api.SETTINGS_DOCTYPE else state.report
		),
		get_meta=lambda doctype: SimpleNamespace(issingle=False),
		get_list=Mock(return_value=[{"name": "T1", "status": "Open"}]),
		throw=throw,
		AuthenticationError=frappe.AuthenticationError,
		PermissionError=frappe.PermissionError,
		ValidationError=frappe.ValidationError,
		TimestampMismatchError=frappe.TimestampMismatchError,
	)
	server.db.exists = lambda doctype, name=None: (
		bool(state.report) if doctype == "Report" else (name or doctype) in {"ToDo", "DeskAI Settings_none"}
	)
	monkeypatch.setattr(api, "frappe", server)
	monkeypatch.setattr(api, "_has_permission", lambda dt, ptype, doc=None: (dt, ptype) in state.perms)
	monkeypatch.setattr(api, "_permitted_fields", lambda dt: state.permitted)
	monkeypatch.setattr(
		api, "_save_report", lambda name, dt, settings: (state.saved.append((name, dt, settings)), name)[1]
	)

	bindings = {}

	def binding(action, generation):
		return build_binding(action, actor=ACTOR, site=SITE, policy_generation=generation, expires_at=1200)

	def issue(action, *, policy_generation):
		approval_id = f"{len(bindings):02d}" + APPROVAL_ID[2:]
		bindings[approval_id] = binding(action, policy_generation)
		return approval_id

	def claim(approval_id, action, *, policy_generation):
		if approval_id in bindings.get("claimed", ()):
			raise ContractError("approval has already been claimed")
		assert_binding_matches(bindings[approval_id], binding(action, policy_generation), now=1000)
		bindings.setdefault("claimed", set()).add(approval_id)

	monkeypatch.setattr(api.action_claims, "issue_approval", issue)
	monkeypatch.setattr(api.action_claims, "claim_approval", claim)
	monkeypatch.setattr(api.action_claims, "recorded_outcome", lambda _id: nullcontext())
	return SimpleNamespace(state=state, server=server)


def confirm_payload(payload):
	payload = deepcopy(payload)
	payload["approval_id"] = api.propose_report_save(payload)["approval_id"]
	return payload


def test_proposal_strips_hidden_fields_from_preview_and_settings_without_saving(boundary):
	proposal = api.propose_report_save(json.dumps(request()))

	assert proposal["fields"] == ["name", "status"]
	assert proposal["removed_fields"] == ["secret_note"]
	assert proposal["preview"]["columns"] == ["name", "status"]
	assert boundary.server.get_list.call_args.kwargs["fields"] == ["name", "status"]
	assert "settings" not in proposal and "secret_note" not in json.dumps(proposal["preview"])
	assert boundary.state.saved == []


def test_confirm_saves_only_visible_typed_settings(boundary):
	result = api.confirm_report_save(confirm_payload(request()))

	name, doctype, settings = boundary.state.saved[0]
	saved = json.loads(settings)
	assert (name, doctype, result["status"]) == ("Open ToDos", "ToDo", "saved")
	assert saved["fields"] == [["name", "ToDo"], ["status", "ToDo"]]
	assert saved["filters"] == [["ToDo", "status", "=", "Open"]]
	assert "secret_note" not in settings
	assert saved["order_by"] == "`tabToDo`.`creation` desc"


@pytest.mark.parametrize("missing", [("Report", "create"), ("ToDo", "read")])
def test_new_report_requires_create_and_source_read(boundary, missing):
	boundary.state.perms.discard(missing)
	with pytest.raises(frappe.PermissionError):
		api.propose_report_save(request())


def test_all_fields_hidden_is_rejected(boundary):
	with pytest.raises(frappe.ValidationError, match="No requested field"):
		api.propose_report_save(request(args={"fields": ["secret_note"]}))


@pytest.mark.parametrize(
	"args",
	[
		{"filters": [["secret_note", "=", "x"]]},
		{"order_by": {"field": "secret_note", "direction": "asc"}},
		{"filters": [["status", "; drop", "x"]]},
		{"filters": [["status", "in", "Open"]]},
		{"fields": ["status; select 1"]},
		{"page_length": 100000},
	],
)
def test_hidden_or_malformed_filters_order_and_fields_are_rejected(boundary, args):
	with pytest.raises(frappe.ValidationError):
		api.propose_report_save(request(args=args))


def test_unknown_arguments_are_rejected(boundary):
	for extra in ({"report_type": "Query Report"}, {"query": "select 1"}, {"json": "{}"}):
		with pytest.raises(frappe.ValidationError, match="unrecognized"):
			api.propose_report_save(request(args=extra))


@pytest.mark.parametrize("report_type", ["Query Report", "Script Report", "Custom Report"])
def test_existing_non_builder_reports_are_never_edited(boundary, report_type):
	boundary.state.report = existing_report(report_type=report_type)
	with pytest.raises(frappe.ValidationError, match="Report Builder"):
		api.propose_report_save(request(revision=REVISION))
	assert boundary.state.saved == []


def test_standard_report_and_ref_doctype_swap_are_rejected(boundary):
	boundary.state.report = existing_report(is_standard="Yes")
	with pytest.raises(frappe.ValidationError, match="Standard"):
		api.propose_report_save(request(revision=REVISION))
	boundary.state.report = existing_report(ref_doctype="User")
	with pytest.raises(frappe.ValidationError, match="source DocType"):
		api.propose_report_save(request(revision=REVISION))


def test_non_owner_needs_report_write(boundary):
	boundary.state.report = existing_report(owner="other@example.test")
	boundary.state.perms.discard(("Report", "write"))
	with pytest.raises(frappe.PermissionError):
		api.propose_report_save(request(revision=REVISION))
	boundary.state.perms.add(("Report", "write"))
	assert api.propose_report_save(request(revision=REVISION))["exists"] is True


def test_source_read_is_required_for_existing_reports_too(boundary):
	boundary.state.report = existing_report()
	boundary.state.perms.discard(("ToDo", "read"))
	with pytest.raises(frappe.PermissionError):
		api.propose_report_save(request(revision=REVISION))


def test_stale_revision_is_rejected_at_proposal_and_confirmation(boundary):
	boundary.state.report = existing_report()
	with pytest.raises(frappe.TimestampMismatchError):
		api.propose_report_save(request(revision="2020-01-01 00:00:00"))

	payload = confirm_payload(request(revision=REVISION))
	boundary.state.report.modified = "2026-12-01 12:30:00"
	with pytest.raises(frappe.TimestampMismatchError):
		api.confirm_report_save(payload)
	assert boundary.state.saved == []


def test_new_report_name_taken_between_propose_and_confirm_is_stale(boundary):
	payload = confirm_payload(request())
	boundary.state.report = existing_report()
	with pytest.raises(frappe.TimestampMismatchError):
		api.confirm_report_save(payload)


def test_replay_of_a_claimed_approval_is_denied_and_saves_once(boundary):
	payload = confirm_payload(request())
	api.confirm_report_save(payload)
	with pytest.raises(frappe.ValidationError, match="already been claimed"):
		api.confirm_report_save(payload)
	assert len(boundary.state.saved) == 1


def test_field_visibility_change_between_propose_and_confirm_voids_approval(boundary):
	payload = confirm_payload(request(args={"filters": []}))
	boundary.state.permitted = ["name", "creation", "owner"]
	with pytest.raises(frappe.ValidationError, match="does not match"):
		api.confirm_report_save(payload)
	assert boundary.state.saved == []


@pytest.mark.parametrize("drift", ["generation", "disabled", "unlisted", "cutover"])
def test_policy_change_between_propose_and_claim_blocks_the_save(boundary, drift):
	payload = confirm_payload(request())
	settings = boundary.state.settings
	if drift == "generation":
		settings.policy_generation = 5
	elif drift == "disabled":
		settings.enabled, settings.policy_generation = 0, 5
	elif drift == "unlisted":
		settings.allowed_actions, settings.policy_generation = "[]", 5
	else:
		settings.cutover_status = "Cutover Required"

	with pytest.raises((frappe.PermissionError, frappe.ValidationError)):
		api.confirm_report_save(payload)
	assert boundary.state.saved == []


def test_changed_arguments_do_not_match_the_approval(boundary):
	payload = confirm_payload(request())
	payload["action"]["args"]["filters"] = []
	with pytest.raises(frappe.ValidationError, match="does not match"):
		api.confirm_report_save(payload)


def test_confirmation_requires_its_dedicated_endpoint(boundary):
	payload = confirm_payload(request())
	boundary.server.local.request.path = "/api/method/frappe.desk.query_report.save"
	with pytest.raises(frappe.PermissionError):
		api.confirm_report_save(payload)


def test_guest_and_foreign_context_are_rejected(boundary):
	boundary.server.session.user = "Guest"
	with pytest.raises(frappe.AuthenticationError):
		api.propose_report_save(request())
	boundary.server.session.user = ACTOR
	payload = request()
	payload["context"]["user"] = "someone@else.test"
	with pytest.raises(frappe.PermissionError):
		api.propose_report_save(payload)


def test_module_never_references_the_query_report_endpoint_and_registers_kind():
	source = open(api.__file__).read()
	assert "query_report" not in source
	from huf.ai.deskai import action_registry

	assert action_registry.get("report_builder_save").requires_confirmation is True
