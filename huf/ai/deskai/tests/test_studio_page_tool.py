"""deskai_propose_studio_page: params -> archetype plan -> validated blueprint -> the shared proposal path."""

# ruff: noqa: S101

from unittest.mock import patch

import pytest

from huf.ai.deskai.tools import declarations, propose_tools, session, speed

PARAMS = {"app": "new:Library", "archetype": "work_queue", "title": "Open loans", "doctype": "Loan", "fields": ["book", "status"]}
PLAN = {"version": 2, "app": {"title": "Library", "slug": "library"}, "pages": [], "bindings": [], "actions": []}


def _run(params, existing=None):
	captured = {}

	def fake_proposal(**kwargs):
		captured.update(kwargs)
		return {"status": "proposed"}

	with (
		patch("huf.ai.deskai.studio_authoring.archetypes.build_plan", return_value=PLAN) as build,
		patch("huf.ai.deskai.studio_authoring.existing_app.find", return_value=existing),
		patch("huf.ai.deskai.studio_authoring.existing_app.authorize") as authorize,
		patch("huf.ai.deskai.studio_authoring.plan.validate_plan", side_effect=lambda p, existing_app=False: p) as validate,
		patch.object(propose_tools, "_proposal", side_effect=fake_proposal),
	):
		fn = propose_tools.deskai_propose_studio_page.__wrapped__
		fn({}, "C-1", params=params)
	return captured, build, authorize, validate


def test_params_are_compiled_validated_and_bound_to_the_proposal():
	captured, build, authorize, validate = _run(dict(PARAMS))
	build.assert_called_once()
	validate.assert_called_once()
	assert captured["args"] == {"blueprint": PLAN, "params": PARAMS}
	assert captured["target"] == ("Studio App", "library", "new")
	authorize.assert_not_called()


def test_existing_app_is_authorized():
	_, _, authorize, validate = _run(dict(PARAMS), existing="library")
	authorize.assert_called_once_with("library")
	assert validate.call_args.kwargs == {"existing_app": True}


def test_json_string_params_and_bad_params():
	captured, *_ = _run('{"app": "new:Library"}')
	assert captured["args"]["params"] == {"app": "new:Library"}
	with pytest.raises(session.ToolError, match="JSON object"):
		_run("{not json")
	with pytest.raises(session.ToolError, match="object with app"):
		_run(["x"])


def test_tool_is_declared_published_routed_and_counted_as_authoring():
	names = {t["tool_name"] for t in declarations.DESKAI_TOOLS}
	assert "deskai_propose_studio_page" in names
	schema = propose_tools.deskai_propose_studio_page.tool_params_schema
	assert set(schema["properties"]["params"]["required"]) == {"app", "archetype", "title", "doctype", "fields"}
	assert "work_queue" in schema["properties"]["params"]["properties"]["archetype"]["enum"]
	assert "deskai_propose_studio_page" in session.AUTHORING_TOOLS
	assert "deskai_propose_studio_page" in speed.STUDIO_TOOLS


def test_studio_guidance_comes_from_the_shipped_skill():
	from huf.ai.skills import builtin_studio

	sections = builtin_studio.sections()
	assert set(sections) == {"routing", "authoring", "semantics"}
	assert "deskai_propose_studio_page" in speed.STUDIO_ROUTING_GUIDANCE
	assert builtin_studio.get_studio_skill_manifest()["name"] == "huf_studio"
	assert len(sections["routing"]) < 1200


def test_rejection_messages_name_the_fix():
	from huf.ai.deskai.contracts import ContractError
	from huf.ai.deskai.studio_authoring import validator
	from huf.ai.deskai.studio_authoring.blocks._util import _object

	with pytest.raises(ContractError, match=r"unknown: type; missing: kind"):
		_object({"type": "x"}, {"kind"})
	with pytest.raises(ContractError, match=r"never 'type'.*use one of: .*data_table"):
		validator._block_module({"type": "data_table"})
