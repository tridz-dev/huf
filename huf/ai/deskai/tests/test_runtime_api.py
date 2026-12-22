# ruff: noqa: S101

from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from huf.ai.deskai import runtime_api
from huf.ai.deskai.contracts import ContractError


def _context(user="u@example.test"):
	return {
		"version": 1,
		"context_id": "ctx-1",
		"site": "deskai.test",
		"user": user,
		"route": "/app/home",
		"doctype": None,
		"docname": None,
		"modified": None,
	}


def _settings():
	return SimpleNamespace(
		enabled=1,
		default_agent="agent-1",
		allowed_actions='["open_record"]',
		launcher_position="Bottom Right",
		launcher_style="Icon Only",
		voice_enabled=0,
		cutover_status="Suppression Verified",
		api_key="must-not-leak",
		legacy_snapshot="private",
	)


def _authorized_runtime():
	stack = ExitStack()
	stack.enter_context(patch.object(runtime_api.frappe, "session", SimpleNamespace(user="u@example.test")))
	stack.enter_context(patch.object(runtime_api.frappe, "local", SimpleNamespace(site="deskai.test")))
	stack.enter_context(patch.object(runtime_api.frappe, "get_single", return_value=_settings()))
	stack.enter_context(
		patch.object(runtime_api.frappe, "db", SimpleNamespace(exists=Mock(return_value=False)))
	)
	return stack, stack.enter_context(patch.object(runtime_api, "_authorize_agent"))


def test_bootstrap_returns_allowlisted_settings_and_checks_default_agent():
	stack, authorize_agent = _authorized_runtime()
	with stack:
		result = runtime_api.bootstrap(_context())

	assert result["settings"]["enabled"] is True
	assert "api_key" not in result["settings"]
	assert "legacy_snapshot" not in result["settings"]
	authorize_agent.assert_called_once_with("agent-1", "u@example.test")


def test_context_must_match_session_identity_and_site():
	with (
		_authorized_runtime()[0],
		patch.object(runtime_api.frappe, "throw", side_effect=RuntimeError("context does not match")),
	):
		with pytest.raises(RuntimeError, match="context does not match"):
			runtime_api.bootstrap(_context(user="other@example.test"))


def test_ambiguous_legacy_cutover_fails_closed():
	settings = _settings()
	settings.cutover_status = "Cutover Required"
	with (
		patch.object(runtime_api.frappe, "get_single", return_value=settings),
		patch.object(runtime_api.frappe, "db", SimpleNamespace(exists=Mock(return_value=False))),
		patch.object(runtime_api.frappe, "throw", side_effect=RuntimeError("blocked")),
	):
		with pytest.raises(RuntimeError, match="blocked"):
			runtime_api._runtime_settings()


def test_start_conversation_strictly_validates_and_uses_queued_entry():
	payload = {"version": 1, "agent_name": "agent-1", "prompt": "Help", "context": _context()}
	with (
		_authorized_runtime()[0],
		patch.object(runtime_api, "run_agent_sync_chat", return_value={"conversation_id": "C-1"}) as run,
		patch("huf.ai.deskai.tools.session.stamp_context") as stamp,
	):
		assert runtime_api.start_conversation(payload) == {"conversation_id": "C-1"}
	run.assert_called_once_with(
		agent_name="agent-1", prompt="Help", channel_id="deskai", create_new=True, now=False
	)
	stamp.assert_called_once_with("C-1", payload["context"])


def test_start_conversation_rejects_generic_execution_fields():
	with _authorized_runtime()[0]:
		with pytest.raises(ContractError, match="must contain"):
			runtime_api.start_conversation(
				{"version": 1, "agent_name": "agent", "prompt": "go", "context": _context(), "now": True}
			)


def test_resolver_hook_routes_context_to_an_app_assistant():
	stack, authorize_agent = _authorized_runtime()
	resolver = Mock(return_value="app-agent")
	with stack, patch.object(runtime_api.frappe, "get_hooks", return_value=["app.resolver"]), \
		patch.object(runtime_api.frappe, "get_attr", return_value=resolver), \
		patch.object(runtime_api, "agent_display", return_value={"title": "App"}):
		result = runtime_api.bootstrap(_context())
	assert result["settings"]["default_agent"] == "app-agent"
	resolver.assert_called_once()
	assert resolver.call_args.kwargs["default_agent"] == "agent-1"
	assert authorize_agent.call_args_list[-1].args == ("app-agent", "u@example.test")


def test_resolver_naming_an_unusable_agent_keeps_the_default():
	def authorize(name, user):
		if name == "app-agent":
			raise runtime_api.frappe.PermissionError("no")

	with patch.object(runtime_api.frappe, "get_hooks", return_value=["app.resolver"]), \
		patch.object(runtime_api.frappe, "get_attr", return_value=Mock(return_value="app-agent")), \
		patch.object(runtime_api, "_authorize_agent", side_effect=authorize):
		assert runtime_api.resolve_agent(_context(), "u@example.test", "agent-1") == "agent-1"


def test_failing_resolver_is_skipped():
	with patch.object(runtime_api.frappe, "get_hooks", return_value=["app.bad"]), \
		patch.object(runtime_api.frappe, "get_attr", return_value=Mock(side_effect=ValueError("boom"))), \
		patch.object(runtime_api.frappe, "log_error"):
		assert runtime_api.resolve_agent(_context(), "u@example.test", "agent-1") == "agent-1"


def test_agent_display_defaults_from_agent_and_hook_overrides():
	row = {"agent_name": "Shop Assistant", "agent_icon": "", "agent_color": "#123456"}
	hook = Mock(return_value={"title": "Shop helper", "icon": "square-asterisk", "placeholder": "Ask the shop"})
	with patch.object(runtime_api.frappe, "db", SimpleNamespace(get_value=Mock(return_value=row))), \
		patch.object(runtime_api.frappe, "get_hooks", return_value=["app.display"]), \
		patch.object(runtime_api.frappe, "get_attr", return_value=hook):
		display = runtime_api.agent_display("shop-agent")
	assert display == {"title": "Shop helper", "icon": "square-asterisk", "placeholder": "Ask the shop", "color": "#123456"}
	hook.assert_called_once_with(agent_name="shop-agent")


def test_agent_display_without_agent_is_huf_default():
	assert runtime_api.agent_display(None)["title"] == "Huf AI"


def _display_with(row, hook_result=None):
	hook = Mock(return_value=hook_result)
	with patch.object(runtime_api.frappe, "db", SimpleNamespace(get_value=Mock(return_value=row))), \
		patch.object(runtime_api.frappe, "get_hooks", return_value=["app.display"] if hook_result is not None else []), \
		patch.object(runtime_api.frappe, "get_attr", return_value=hook):
		return runtime_api.agent_display("a-1")


def test_agent_display_drops_unsafe_colour_and_icon_from_the_agent_row():
	display = _display_with({"agent_name": "Shop", "agent_icon": "<img src=x onerror=1>", "agent_color": "red;background:url(x)"})
	assert display["icon"] == "" and display["color"] == ""
	assert display["title"] == "Shop"


def test_agent_display_hook_values_are_validated_too():
	display = _display_with(
		{"agent_name": "Shop", "agent_icon": "", "agent_color": ""},
		{"title": "Line1\nLine2\x07", "icon": "Not An Icon!", "color": "#12345", "placeholder": "x" * 500},
	)
	assert display["title"] == "Line1 Line2"
	assert display["icon"] == "" and display["color"] == ""
	assert len(display["placeholder"]) == 120


def test_agent_display_title_is_one_capped_line():
	display = _display_with({"agent_name": "A\r\nB" + "z" * 300, "agent_icon": "square-asterisk", "agent_color": "#abc"})
	assert "\n" not in display["title"] and len(display["title"]) <= 120
	assert display["icon"] == "square-asterisk" and display["color"] == "#abc"


def test_agent_display_keeps_alpha_hex_rgb_hsl_and_var_colours():
	from huf.ai.deskai.runtime_api import _clean_display

	for colour in ("#abcd", "#11223344", "rgb(1, 2, 3)", "rgba(1,2,3,0.5)", "hsl(210 50% 40% / 0.8)", "var(--brand-primary)"):
		assert _clean_display("color", colour) == colour, colour
	for colour in ("#12345", "rgb(1,2,3);x:url(y)", "var(--a);color:red", "url(x)", "expression(alert(1))"):
		assert _clean_display("color", colour) == "", colour
