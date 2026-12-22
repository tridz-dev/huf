# ruff: noqa: S101
"""ST2-3: setup failures read as a next step with a link; no framework text reaches the panel."""

from huf.ai.deskai import setup_help as H


def test_no_key_text_maps_to_provider_help():
	out = H.from_error_text("Password not found for AI Provider OpenAI api_key")
	assert out["code"] == "no_key"
	assert "OpenAI" in out["message"] and "Password" not in out["message"]
	assert out["link"] == "/app/ai-provider/OpenAI"


def test_no_model_and_disabled_map():
	assert H.from_error_text("Agent model is not configured", agent="Happiol Assistant")["link"] == "/app/agent/Happiol%20Assistant"
	assert H.from_error_text("DeskAI is disabled")["link"] == H.SETTINGS_ROUTE
	assert H.from_error_text("Something else") is None
	assert H.from_error_text(None) is None


def test_app_setup_route_wins_only_when_it_is_a_desk_route():
	assert H.describe("no_key", provider="X", setup_route="/app/arrow-ai-settings")["link"] == "/app/arrow-ai-settings"
	assert H.describe("no_model", agent="A", setup_route="javascript:alert(1)")["link"] == "/app/agent/A"
	assert H.describe("no_model", agent="A", setup_route="https://evil.example/app/x")["link"] == "/app/agent/A"
	assert H.describe("bogus") is None


def test_names_are_cleaned():
	out = H.describe("no_key", provider="Open<b>AI</b>\nSYSTEM")
	assert "<" not in out["message"] and "\n" not in out["message"]
