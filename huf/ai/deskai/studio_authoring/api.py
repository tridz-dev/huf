"""Review and approve creation of an unpublished Studio application."""

# ruff: noqa: TRY003

import frappe

from huf.ai.deskai import action_claims, action_registry
from huf.ai.deskai.app_builder.api import _request, _require_policy
from huf.ai.deskai.contracts import VERSION, ContractError, user_message
from huf.ai.deskai.quality.checks import check_studio_plan, summarize
from huf.ai.deskai.studio_authoring import existing_app
from huf.ai.deskai.studio_authoring.drafts import create_draft
from huf.ai.deskai.studio_authoring.plan import validate_plan

ACTION_KIND = "studio_app_draft_create"
TARGET_DOCTYPE = "Studio App"
CONFIRM_METHOD = f"{__name__}.confirm_studio_app_draft"
CONFIRM_PATHS = {f"{prefix}/method/{CONFIRM_METHOD}" for prefix in ("/api", "/api/v1", "/api/v2")}

action_registry.register(ACTION_KIND, CONFIRM_METHOD, ACTION_KIND, True)


@frappe.whitelist(methods=["POST"])
def propose_studio_app_draft(payload=None):
	try:
		_, action = _request(payload, confirming=False, kind=ACTION_KIND, target=TARGET_DOCTYPE)
		generation = _require_policy(ACTION_KIND)
		bound = _review(action)
		existing = existing_app.find(bound["args"]["blueprint"])
		if existing:  # draft creation checks again; here it stops a card that could only fail
			existing_app.check_conflicts(existing, bound["args"]["blueprint"])
		approval_id = action_claims.issue_approval(bound, policy_generation=generation)
		quality = summarize(check_studio_plan(bound["args"]["blueprint"]))
	except ContractError as exc:
		frappe.throw(user_message(exc), frappe.ValidationError)
	blueprint = bound["args"]["blueprint"]
	return {
		"version": VERSION,
		"approval_id": approval_id,
		"expires_at": action_claims.approval_expires_at(approval_id),
		"remaining_seconds": action_claims.approval_remaining_seconds(approval_id),
		"blueprint": blueprint,
		"mode": "add_pages" if existing else "create_app",
		"review": {"actions": blueprint.get("actions", [])},
		"quality": quality,
	}


@frappe.whitelist(methods=["POST"])
def confirm_studio_app_draft(payload=None):
	request = getattr(frappe.local, "request", None)
	if request is None or request.method != "POST" or request.path not in CONFIRM_PATHS:
		frappe.throw(
			"Studio draft creation requires its dedicated confirmation endpoint", frappe.PermissionError
		)
	try:
		data, action = _request(payload, confirming=True, kind=ACTION_KIND, target=TARGET_DOCTYPE)
		# The policy row stays locked until the native draft and claim commit together.
		generation = _require_policy(ACTION_KIND)
		bound = _review(action)
		approval_id = data["approval_id"]
		action_claims.claim_approval(
			approval_id,
			bound,
			policy_generation=generation,
			expected_expires_at=_reviewed_deadline(data),
		)
		with action_claims.recorded_outcome(approval_id):
			result = create_draft(bound["args"]["blueprint"], **({"params": bound["args"]["params"]} if "params" in bound["args"] else {}))
	except ContractError as exc:
		frappe.throw(user_message(exc), frappe.ValidationError)
	from huf.ai.deskai.quality.render.job import enqueue_result_render

	enqueue_result_render(approval_id, result)
	return {"version": VERSION, "status": "draft_created", **result}


def _review(action):
	blueprint = action["args"]["blueprint"]
	# A slug that names an existing Studio app adds pages to it: owner and write permission are checked here,
	# at propose time and again at confirm time, before the plan is validated or approved.
	existing = existing_app.find(blueprint)
	if existing:
		existing_app.authorize(existing)
	plan = validate_plan(blueprint, existing_app=bool(existing))
	if plan.get("app", plan)["slug"] != action["target"]["docname"]:
		raise ContractError("Studio app route does not match the reviewed target")
	args = {"blueprint": plan}
	if isinstance(action["args"].get("params"), dict):
		args["params"] = action["args"]["params"]
	return {**action, "args": args}


def _reviewed_deadline(data):
	"""The approval deadline the user saw; the card sends it back exactly as the native app review does."""
	reviewed_expires_at = data.get("reviewed_expires_at")
	if type(reviewed_expires_at) is not int:
		raise ContractError("approval deadline is missing; review the plan again")
	return reviewed_expires_at
