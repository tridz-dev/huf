"""Builder proposal and confirmation: what an approval binds, and what is refused at Apply time."""

# ruff: noqa: S101

import pytest

from huf.ai.deskai import action_registry
from huf.ai.deskai.builder_authoring import api, publish_api
from huf.ai.deskai.builder_authoring.errors import BuilderError
from huf.ai.deskai.quality.render import job
from huf.ai.deskai.tests import builder_fakes as fakes

KINDS = (api.PAGE_KIND, api.PATCH_KIND, publish_api.ACTION_KIND)
OPS = [{"op": "set_text", "block": "h1a2", "text": "New"}]


@pytest.fixture
def desk(monkeypatch):
	server, service, claims = fakes.fake_frappe(KINDS), fakes.fake_service(), fakes.Claims()
	for module in (api, publish_api):
		monkeypatch.setattr(module, "frappe", server)
		monkeypatch.setattr(module, "service", service)
		monkeypatch.setattr(module, "action_claims", claims)
	server.service, server.claims = service, claims
	server.rendered = []
	monkeypatch.setattr(job, "enqueue_result_render", lambda approval, outcome: server.rendered.append(outcome))
	return server


def create(desk, spec=None, **extra):
	desk.local.request.path = f"/api/method/{api.CONFIRM_PAGE}"
	return fakes.payload(api.PAGE_KIND, {"spec": spec or fakes.SPEC}, docname="courses", revision="new", **extra)


def patch(desk, **extra):
	desk.local.request.path = f"/api/method/{api.CONFIRM_PATCH}"
	return fakes.payload(api.PATCH_KIND, {"ops": OPS}, **extra)


def publish(desk, **extra):
	desk.local.request.path = f"/api/method/{publish_api.CONFIRM_METHOD}"
	return fakes.payload(publish_api.ACTION_KIND, {}, **extra)


def approve(request):
	return {**request, "approval_id": "a" * 43}


def test_kinds_have_a_risk_and_a_dedicated_confirm_path():
	assert [action_registry.risk_of(kind) for kind in KINDS] == ["reversible", "reversible", "risky"]
	from huf.ai.deskai.modes.approval_modes import _is_dedicated_confirm

	for method in (api.CONFIRM_PAGE, api.CONFIRM_PATCH, publish_api.CONFIRM_METHOD):
		assert _is_dedicated_confirm(method)


def test_create_is_reviewed_then_saved_as_a_draft(desk):
	review = api.propose_builder_page(create(desk))
	desk.service.create.assert_not_called()
	assert review["exposure"]["doctype"] == "Course"
	assert review["quality"]["findings"][0] == {
		"check": "no_detail_page", "severity": "warning", "where": "source", "message": "No page.", "fix": "",
	}  # fmt: skip
	result = api.confirm_builder_page(approve(create(desk)))
	assert result["status"] == "draft_created"
	assert result["editor_url"] == "/builder/page/page-1a2b"
	assert desk.claims.outcomes == ["Applied"]
	assert desk.rendered[0]["page"] == "page-1a2b"


def test_create_reports_every_spec_error(desk):
	desk.service.validate.side_effect = lambda spec: {
		"ok": False,
		"errors": [
			{"path": "route", "code": "route_taken", "message": "Taken."},
			{"path": "source.public_filter", "code": "missing", "message": "Say which records are public."},
		],
	}
	with pytest.raises(fakes.Invalid) as caught:
		api.propose_builder_page(create(desk))
	assert "route: Taken." in str(caught.value)
	assert "source.public_filter: Say which" in str(caught.value)
	assert desk.claims.issued is None


def test_approval_is_bound_to_spec_digest_and_exposure(desk):
	api.propose_builder_page(create(desk))
	with pytest.raises(fakes.Invalid, match="does not match"):
		api.confirm_builder_page(approve(create(desk, {**fakes.SPEC, "title": "Other"})))
	good = desk.service.validate.side_effect
	desk.service.validate.side_effect = lambda spec: {**good(spec), "digest": "other"}
	with pytest.raises(fakes.Invalid, match="does not match"):
		api.confirm_builder_page(approve(create(desk)))
	desk.service.validate.side_effect = lambda spec: {**good(spec), "exposure": {**fakes.EXPOSURE, "fields": ["campus"]}}
	with pytest.raises(fakes.Invalid, match="does not match"):
		api.confirm_builder_page(approve(create(desk)))
	desk.service.create.assert_not_called()


def test_a_new_matching_record_does_not_void_the_approval(desk):
	api.propose_builder_page(create(desk))
	good = desk.service.validate.side_effect
	desk.service.validate.side_effect = lambda spec: {
		**good(spec), "exposure": {**fakes.EXPOSURE, "matching_records": 4, "text": "4 now"},
	}  # fmt: skip
	assert api.confirm_builder_page(approve(create(desk)))["status"] == "draft_created"


def test_a_saved_page_that_differs_from_the_review_is_not_kept(desk):
	api.propose_builder_page(create(desk))
	desk.service.create.return_value = {**desk.service.create.return_value, "digest": "other"}
	with pytest.raises(fakes.Invalid, match="nothing was kept"):
		api.confirm_builder_page(approve(create(desk)))
	assert desk.claims.outcomes == ["Failed"]


@pytest.mark.parametrize(
	("confirm", "build"),
	[
		(api.confirm_builder_page, create),
		(api.confirm_builder_patch, patch),
		(publish_api.confirm_builder_publish, publish),
	],
)
def test_confirm_needs_its_own_endpoint(desk, confirm, build):
	request = approve(build(desk))
	desk.local.request.path = "/api/method/huf.ai.agent.run"
	with pytest.raises(fakes.PermissionDenied, match="dedicated POST"):
		confirm(request)


def test_disabled_kind_foreign_user_and_missing_permission_are_refused(desk):
	desk.settings.allowed_actions = '["builder_draft_patch"]'
	with pytest.raises(fakes.PermissionDenied, match="not enabled"):
		api.propose_builder_page(create(desk))
	desk.settings.allowed_actions = '["builder_page_draft_create", "builder_publish_page"]'
	desk.session.user = "someone@example.test"
	with pytest.raises(fakes.PermissionDenied, match="current session"):
		api.propose_builder_page(create(desk))
	desk.session.user = fakes.ACTOR
	desk.page.check_permission.side_effect = fakes.PermissionDenied("no write")
	with pytest.raises(fakes.PermissionDenied):
		publish_api.propose_builder_publish(publish(desk))


def test_a_create_cannot_target_an_existing_revision_and_no_extra_arguments(desk):
	request = fakes.payload(api.PAGE_KIND, {"spec": fakes.SPEC})
	with pytest.raises(fakes.Invalid, match="reviewed context"):
		api.propose_builder_page(request)
	request = create(desk)
	request["action"]["args"]["publish"] = True
	with pytest.raises(fakes.Invalid, match="arguments"):
		api.propose_builder_page(request)


def test_patch_dry_runs_then_writes_the_draft(desk):
	review = api.propose_builder_patch(patch(desk))
	assert desk.service.patch.call_args.kwargs == {"dry_run": True}
	assert review["diff"][0]["after"] == "New"
	assert review["live"] is False
	result = api.confirm_builder_patch(approve(patch(desk)))
	assert desk.service.patch.call_args.kwargs == {}
	assert (result["status"], result["draft_only"], result["changes"]) == ("draft_updated", True, 1)


def test_stale_page_is_reported_as_a_timestamp_mismatch(desk):
	desk.service.patch.side_effect = BuilderError("stale_revision", "The page changed since you read it.")
	with pytest.raises(fakes.Stale, match="changed"):
		api.propose_builder_patch(patch(desk))


def test_publish_binds_what_the_reviewer_saw(desk):
	review = publish_api.propose_builder_publish(publish(desk))
	assert (review["guest_visible"], review["becomes_home"]) == (True, False)
	before = desk.service.publish_review.side_effect
	desk.service.publish_review.side_effect = lambda *a: {**before(*a), "becomes_home": True}
	with pytest.raises(fakes.Invalid, match="does not match"):
		publish_api.confirm_builder_publish(approve(publish(desk)))
	desk.service.publish.assert_not_called()
	desk.service.publish_review.side_effect = before
	result = publish_api.confirm_builder_publish(approve(publish(desk)))
	desk.service.publish.assert_called_once_with("page-1a2b", fakes.REVISION, "d1")
	assert (result["status"], result["route"]) == ("published_verified", "courses")
	assert desk.claims.unverified == []


def test_home_reaches_the_service_and_nothing_else_does(desk):
	request = publish(desk)
	request["action"]["args"] = {"home": True}
	desk.service.publish_review.side_effect = lambda page, revision, home=False: {
		"page": page, "title": "T", "route": "courses", "digest": "d1", "revision": revision, "exposure": None,
		"guest_visible": True, "becomes_home": home, "replaces_home": "old" if home else None,
	}  # fmt: skip
	review = publish_api.propose_builder_publish(request)
	assert (review["becomes_home"], review["replaces_home"]) == (True, "old")
	with pytest.raises(fakes.Invalid, match="does not match"):
		publish_api.confirm_builder_publish(approve(publish(desk)))
	publish_api.confirm_builder_publish(approve(request))
	desk.service.publish.assert_called_once_with("page-1a2b", fakes.REVISION, "d1", home=True)
	for args in ({"home": False}, {"home": "yes"}, {"home": True, "route": "x"}):
		request["action"]["args"] = args
		with pytest.raises(fakes.Invalid):
			publish_api.propose_builder_publish(request)


@pytest.mark.parametrize("checked", [{"published": True, "rendered": {"ok": False}}, RuntimeError("x")])
def test_a_failing_check_after_publish_is_reported_not_raised(desk, checked):
	publish_api.propose_builder_publish(publish(desk))
	if isinstance(checked, Exception):
		desk.service.check.side_effect = checked
	else:
		desk.service.check.return_value = checked
	result = publish_api.confirm_builder_publish(approve(publish(desk)))
	assert result["status"] == "published_unverified"
	assert result["verification_error"]
	assert desk.claims.outcomes == ["Applied"]
	assert desk.claims.unverified == ["render_check_failed"]
