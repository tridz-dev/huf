"""Exercise the Web Page creation approval boundary, claim binding and value validation."""

# ruff: noqa: S101, TRY003

import json
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import frappe
import pytest

from huf.ai.deskai import action_registry
from huf.ai.deskai import webpage_action_api as api
from huf.ai.deskai.action_policy import assert_binding_matches, build_binding
from huf.ai.deskai.contracts import ContractError

ACTOR = "editor@example.test"
SITE = "huf.example.test"
REVISION = "2026-12-01 12:00:00"
APPROVAL_ID = "x" * 43


def fields():
	return [
		SimpleNamespace(fieldname="heading", fieldtype="Data", reqd=1, options=None),
		SimpleNamespace(fieldname="body", fieldtype="Small Text", reqd=0, options=None),
		SimpleNamespace(fieldname="count", fieldtype="Int", reqd=0, options=None),
		SimpleNamespace(fieldname="wide", fieldtype="Check", reqd=0, options=None),
		SimpleNamespace(fieldname="tone", fieldtype="Select", reqd=0, options="calm\nbold"),
		SimpleNamespace(fieldname="hero", fieldtype="Attach Image", reqd=0, options=None),
		SimpleNamespace(fieldname="sec", fieldtype="Section Break", reqd=0, options=None),
	]


def request(**args):
	base = {"title": "Launch", "route": "launch/2026", "published": False, "values": {"heading": "Hello"}}
	base.update(args)
	return {
		"version": 1,
		"context": {
			"version": 1,
			"context_id": "ctx-1",
			"site": SITE,
			"user": ACTOR,
			"route": "/app/web-template/hero",
			"doctype": "Web Template",
			"docname": "hero",
			"modified": REVISION,
		},
		"action": {
			"version": 1,
			"kind": "web_page_create",
			"target": {"doctype": "Web Template", "docname": "hero"},
			"context_id": "ctx-1",
			"expected_revision": REVISION,
			"idempotency_key": "web-page-1",
			"args": base,
		},
	}


@pytest.fixture
def boundary(monkeypatch):
	settings = SimpleNamespace(
		enabled=1,
		default_agent=None,
		allowed_actions='["web_page_create"]',
		launcher_position="bottom-right",
		launcher_style="icon",
		voice_enabled=0,
		cutover_status="Suppression Verified",
		policy_generation=4,
	)
	template = Mock()
	template.name = "hero"
	template.type = "Section"
	template.standard = 0
	template.modified = REVISION
	template.fields = fields()
	template.get_template.return_value = "<h1>{{ heading }}</h1>"
	created = []

	def make_page(data):
		page = Mock()
		page.name = "launch-2026"
		page.route = data["route"]
		page.published = data["published"]
		created.append(data)
		return page

	order = Mock()
	exists = {"files": {"/files/hero.png"}, "routes": set()}

	def db_exists(doctype, filters=None):
		if doctype == "File":
			return filters["file_url"] in exists["files"] and filters["is_private"] == 0
		return filters["route"] in exists["routes"]

	def get_doc(doctype, name=None, for_update=False):
		if isinstance(doctype, dict):
			return make_page(doctype)
		return {api.SETTINGS_DOCTYPE: settings, "Web Template": template}[doctype]

	def throw(message, error):
		raise error(message)

	server = SimpleNamespace(
		session=SimpleNamespace(user=ACTOR),
		local=SimpleNamespace(
			site=SITE,
			request=SimpleNamespace(
				method="POST", path="/api/method/huf.ai.deskai.webpage_action_api.confirm_web_page_create"
			),
		),
		db=SimpleNamespace(get_value=Mock(), exists=db_exists),
		get_doc=get_doc,
		has_permission=order.has_permission,
		throw=throw,
		AuthenticationError=frappe.AuthenticationError,
		PermissionError=frappe.PermissionError,
		ValidationError=frappe.ValidationError,
		TimestampMismatchError=frappe.TimestampMismatchError,
	)
	monkeypatch.setattr(api, "frappe", server)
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
	return SimpleNamespace(
		server=server, settings=settings, template=template, created=created, exists=exists, order=order
	)


def confirm_payload(**args):
	payload = request(**args)
	payload["approval_id"] = api.propose_web_page_create(payload)["approval_id"]
	return payload


def test_registered_once_with_confirmation_required():
	spec = action_registry.get("web_page_create")
	assert spec.requires_confirmation is True
	assert spec.policy_capability == "web_page_create"
	assert spec.handler.endswith("confirm_web_page_create")


def test_proposal_creates_nothing_and_reviews_normalized_values(boundary):
	review = api.propose_web_page_create(json.dumps(request(values={"heading": "Hi", "count": 3})))
	assert review["route"] == "launch/2026"
	assert review["published"] is False
	assert review["values"] == {"heading": "Hi", "count": 3}
	assert review["template_revision"] == REVISION
	assert boundary.created == []


def test_confirm_creates_unpublished_page_builder_page_without_code_fields(boundary):
	result = api.confirm_web_page_create(confirm_payload())
	data = boundary.created[0]
	assert result["status"] == "created_unpublished"
	assert data["doctype"] == "Web Page" and data["published"] == 0
	assert data["content_type"] == "Page Builder"
	assert not {"javascript", "css", "context_script", "main_section_html", "header"} & set(data)
	assert json.loads(data["page_blocks"][0]["web_template_values"]) == {"heading": "Hello"}
	boundary.order.has_permission.assert_any_call("Web Page", "create", throw=True)


def test_explicit_publication_is_bound_and_reported(boundary):
	result = api.confirm_web_page_create(confirm_payload(published=True))
	assert result["status"] == "created_published"
	assert boundary.created[0]["published"] == 1


@pytest.mark.parametrize(
	"args,match",
	[
		({"values": {"heading": "Hi", "extra": "x"}}, "undeclared"),
		({"values": {}}, "required"),
		({"values": {"heading": "<script>alert(1)</script>"}}, "plain text"),
		({"values": {"heading": "{{ frappe.db }}"}}, "plain text"),
		({"values": {"heading": "x", "count": "3"}}, "integer"),
		({"values": {"heading": "x", "count": True}}, "integer"),
		({"values": {"heading": "x", "tone": "loud"}}, "options"),
		({"values": {"heading": "x", "hero": "/private/files/a.png"}}, "public uploaded"),
		({"values": {"heading": "x", "hero": "/files/missing.png"}}, "public uploaded"),
		({"values": {"heading": "x", "sec": "v"}}, "undeclared"),
		({"route": "/abs"}, "route"),
		({"route": "Up/Case"}, "route"),
		({"route": "a/../b"}, "route"),
		({"route": "app/x"}, "reserved"),
		({"route": "api"}, "reserved"),
		({"title": "<b>x</b>"}, "plain text"),
		({"published": "yes"}, "boolean"),
	],
)
def test_invalid_inputs_are_rejected_without_issuing_approval(boundary, args, match):
	with pytest.raises(frappe.ValidationError, match=match):
		api.propose_web_page_create(request(**args))


def test_unrecognized_arguments_and_missing_published_are_rejected(boundary):
	payload = request()
	payload["action"]["args"]["javascript"] = "x"
	with pytest.raises(frappe.ValidationError, match="unrecognized"):
		api.propose_web_page_create(payload)
	payload = request()
	del payload["action"]["args"]["published"]
	with pytest.raises(frappe.ValidationError, match="unrecognized"):
		api.propose_web_page_create(payload)


def test_existing_route_and_script_templates_and_wrong_types_are_rejected(boundary):
	boundary.exists["routes"].add("launch/2026")
	with pytest.raises(frappe.ValidationError, match="already uses"):
		api.propose_web_page_create(request())
	boundary.exists["routes"].clear()
	boundary.template.get_template.return_value = "<SCRIPT src=x></SCRIPT>"
	with pytest.raises(frappe.ValidationError, match="scripts"):
		api.propose_web_page_create(request())
	boundary.template.get_template.return_value = "ok"
	boundary.template.type = "Navbar"
	with pytest.raises(frappe.ValidationError, match="Section and Component"):
		api.propose_web_page_create(request())


def test_declared_public_image_is_accepted(boundary):
	review = api.propose_web_page_create(request(values={"heading": "x", "hero": "/files/hero.png"}))
	assert review["values"]["hero"] == "/files/hero.png"


def test_stale_template_revision_is_rejected_on_proposal_and_confirmation(boundary):
	payload = confirm_payload()
	boundary.template.modified = "2026-12-02 09:00:00"
	with pytest.raises(frappe.TimestampMismatchError):
		api.confirm_web_page_create(payload)
	with pytest.raises(frappe.TimestampMismatchError):
		api.propose_web_page_create(request())
	assert boundary.created == []


def test_replay_of_a_claimed_approval_creates_no_second_page(boundary):
	payload = confirm_payload()
	api.confirm_web_page_create(payload)
	with pytest.raises(frappe.ValidationError, match="already been claimed"):
		api.confirm_web_page_create(payload)
	assert len(boundary.created) == 1


def test_route_taken_between_propose_and_confirm_is_rejected(boundary):
	payload = confirm_payload()
	boundary.exists["routes"].add("launch/2026")
	with pytest.raises(frappe.ValidationError, match="already uses"):
		api.confirm_web_page_create(payload)
	assert boundary.created == []


def test_changed_arguments_do_not_match_the_approval(boundary):
	payload = confirm_payload()
	payload["action"]["args"]["published"] = True
	with pytest.raises(frappe.ValidationError, match="does not match"):
		api.confirm_web_page_create(payload)
	assert boundary.created == []


@pytest.mark.parametrize("drift", ["generation", "disabled", "unlisted", "cutover"])
def test_policy_change_between_propose_and_claim_blocks_creation(boundary, drift):
	payload = confirm_payload()
	settings = boundary.settings
	if drift == "generation":
		settings.policy_generation += 1
	elif drift == "disabled":
		settings.enabled, settings.policy_generation = 0, settings.policy_generation + 1
	elif drift == "unlisted":
		settings.allowed_actions = '["studio_draft_text"]'
	else:
		settings.cutover_status = "Cutover Required"
	with pytest.raises((frappe.PermissionError, frappe.ValidationError)):
		api.confirm_web_page_create(payload)
	assert boundary.created == []


def test_confirm_requires_dedicated_endpoint_and_authentication(boundary):
	payload = confirm_payload()
	boundary.server.local.request.path = "/api/method/frappe.client.get"
	with pytest.raises(frappe.PermissionError):
		api.confirm_web_page_create(payload)
	boundary.server.local.request.path = (
		"/api/method/huf.ai.deskai.webpage_action_api.confirm_web_page_create"
	)
	boundary.server.session.user = "Guest"
	with pytest.raises(frappe.AuthenticationError):
		api.propose_web_page_create(request())


def test_missing_create_permission_blocks_the_proposal(boundary):
	boundary.order.has_permission.side_effect = frappe.PermissionError("no")
	with pytest.raises(frappe.PermissionError):
		api.propose_web_page_create(request())
	assert boundary.created == []


def test_page_that_does_not_match_the_review_is_rejected(boundary, monkeypatch):
	payload = confirm_payload(published=True)
	real = boundary.server.get_doc

	def get_doc(doctype, name=None, for_update=False):
		page = real(doctype, name, for_update)
		if isinstance(doctype, dict):
			page.published = 0
		return page

	boundary.server.get_doc = get_doc
	with pytest.raises(frappe.ValidationError, match="does not match"):
		api.confirm_web_page_create(payload)
