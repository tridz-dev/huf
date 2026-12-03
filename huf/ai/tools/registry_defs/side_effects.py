"""Side-effect classification for registered tools (used by the eval sandbox)."""


# ---------------------------------------------------------------------------
# Side-effect metadata (T04): none | read | write | external.
# Used by the evaluation sandbox (huf.ai.evals.sandbox). A tool that is not
# classified defaults to ``write`` (default-deny in eval mode); a test fails
# when a registered tool is missing from the classification below.
# ---------------------------------------------------------------------------
SIDE_EFFECT_NONE_TOOLS = frozenset(
	"render_mermaid render_chart show_artifact ask_user list_tool_groups search_tools "
	"describe_tool_group load_tools".split()
)
# Tools not in flow/testrun/effects.py, classified here.
SIDE_EFFECT_OVERRIDES = {
	"s3_list_objects": "read", "s3_search_objects": "read", "s3_get_object_text": "read",
	"handoff_to_human": "external", "create_lead": "write", "setup_gateway": "write",
	"test_gateway_health": "read", "list_pairing_requests": "read", "approve_pairing_code": "write",
	"erp_lookup_customer": "read", "erp_create_order": "write", "erp_order_status": "read",
	"create_ticket": "write", "send_products": "external", "send_wa_flow": "external",
	"lms_list_courses": "read", "lms_enroll": "write", "lms_my_progress": "read",
	"lms_send_certificate": "external",
	# Flow Builder write tools create or change Flow documents (eval mode must deny them).
	"create_flow_draft": "write", "update_flow_draft": "write", "fork_flow_to_draft": "write",
	"preview_flow_publish": "read", "publish_flow_draft": "write",
}


def side_effect_classified(tool_name):
	from huf.ai.flow.testrun.effects import TOOL_EFFECTS

	return (
		tool_name in SIDE_EFFECT_NONE_TOOLS
		or tool_name in SIDE_EFFECT_OVERRIDES
		or tool_name in TOOL_EFFECTS
	)


def _with_side_effect(tools):
	from huf.ai.flow.testrun.effects import TOOL_EFFECTS

	mapping = {"reads": "read", "changes": "write", "sends": "external"}
	out = []
	for tool in tools:
		name = tool.get("tool_name")
		if name in SIDE_EFFECT_NONE_TOOLS:
			effect = "none"
		elif name in SIDE_EFFECT_OVERRIDES:
			effect = SIDE_EFFECT_OVERRIDES[name]
		else:
			effect = mapping.get(TOOL_EFFECTS.get(name), "write")
		out.append({**tool, "side_effect": tool.get("side_effect", effect)})
	return out
