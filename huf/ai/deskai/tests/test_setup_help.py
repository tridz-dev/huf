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


class _DB:
	def __init__(self, agent, auth):
		self.agent, self.auth, self.exists_calls = agent, auth, []

	def get_value(self, doctype, name, fields, as_dict=False):
		return self.agent if doctype == "Agent" else None

	def exists(self, doctype, filters):
		self.exists_calls.append((doctype, filters))
		return self.auth


def _issue(monkeypatch, *, agent, auth=False, writer=True):
	import frappe

	db = _DB(agent, auth)
	monkeypatch.setattr(frappe, "db", db, raising=False)
	monkeypatch.setattr(frappe, "has_permission", lambda doctype, ptype, doc=None: writer, raising=False)
	return H.setup_issue("Agent A"), db


def test_key_presence_is_checked_without_decrypting(monkeypatch):
	"""R6-6: the __Auth row's presence answers 'is a key saved'; nothing is decrypted."""
	import frappe.utils.password as pw

	monkeypatch.setattr(pw, "get_decrypted_password", lambda *a, **k: (_ for _ in ()).throw(AssertionError("decrypted")), raising=False)
	out, db = _issue(monkeypatch, agent={"model": "M", "provider": "OpenAI"}, auth=False)
	assert out["code"] == "no_key" and "OpenAI" in out["message"]
	assert db.exists_calls == [("__Auth", {"doctype": "AI Provider", "name": "OpenAI", "fieldname": "api_key", "encrypted": 1})]
	assert _issue(monkeypatch, agent={"model": "M", "provider": "OpenAI"}, auth=True)[0] is None


def test_setup_detail_only_for_people_who_can_fix_it(monkeypatch):
	"""R6-6: provider and agent names and links go only to users with write on the record; others get a generic line."""
	for agent in ({"model": "M", "provider": "OpenAI"}, {"model": None, "provider": None}):
		out, _ = _issue(monkeypatch, agent=agent, writer=False)
		assert out == H.describe("not_ready")
		assert "link" not in out and "OpenAI" not in out["message"] and "Agent A" not in out["message"]
	out, _ = _issue(monkeypatch, agent={"model": None, "provider": None}, writer=True)
	assert out["code"] == "no_model" and out["link"] == "/app/agent/Agent%20A"


def test_permission_check_failure_reads_as_not_a_writer(monkeypatch):
	import frappe

	def boom(*a, **k):
		raise RuntimeError("no db")
	monkeypatch.setattr(frappe, "has_permission", boom, raising=False)
	assert H.for_viewer(H.describe("disabled"), "Huf DeskAI Settings") == H.describe("not_ready")
	assert H.for_viewer(None, "Agent") is None
