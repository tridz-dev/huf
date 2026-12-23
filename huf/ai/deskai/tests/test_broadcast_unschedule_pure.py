"""Pure tests: unschedule_broadcast permission check, state change and audit; template_check helpers."""

import inspect
from unittest.mock import MagicMock, patch

import frappe
import pytest

from huf.ai.whatsapp.broadcast import api, schedule
from huf.ai.whatsapp.broadcast.checks import start_gate, template_check
from huf.ai.whatsapp.broadcast.support import api_helpers

fn = inspect.unwrap(schedule.unschedule_broadcast)

@pytest.fixture(autouse=True)
def _site_context():
	"""frappe.throw and friends need a bound frappe.local; bind a bare one (no DB connection) when absent."""
	try:
		bound = bool(frappe.local.site)
	except Exception:
		bound = False
	if bound:
		yield
		return
	import os

	sites = os.environ.get("HUF_SITES_PATH") or os.path.join(os.path.dirname(frappe.__file__), "..", "..", "..", "sites")
	frappe.init("happiol-test.localhost", sites_path=os.path.abspath(sites), force=True)
	try:
		yield
	finally:
		frappe.destroy()



def test_unschedule_requires_gateway_write_authority_and_changes_nothing():
	row = {"gateway": "G1"}
	with (
		patch.object(api, "_broadcast_row", return_value=row),
		patch.object(api, "_broadcast_write_allowed", return_value=False) as allowed,
		patch.object(schedule, "unschedule") as unsched,
		patch.object(schedule, "_broadcast_audit") as audit,
		pytest.raises(frappe.PermissionError),
	):
		fn("B1")
	allowed.assert_called_once_with("G1")  # gateway comes from the stored row, not the caller
	unsched.assert_not_called()
	audit.assert_not_called()


def test_unschedule_missing_broadcast_returns_not_found():
	with patch.object(api, "_broadcast_row", return_value={"error": "not_found"}), patch.object(schedule, "unschedule") as unsched:
		assert fn("nope")["error"] == "not_found"
	unsched.assert_not_called()


def test_unschedule_success_writes_audit():
	with (
		patch.object(api, "_broadcast_row", return_value={"gateway": "G1"}),
		patch.object(api, "_broadcast_write_allowed", return_value=True),
		patch.object(schedule, "unschedule", return_value={"broadcast": "B1", "status": "Draft"}),
		patch.object(schedule, "_broadcast_audit") as audit,
	):
		assert fn("B1") == {"success": True, "broadcast": "B1", "status": "Draft"}
	audit.assert_called_once_with("B1", "unscheduled")


def test_unschedule_refusal_returns_error_without_audit():
	exc = start_gate.StartRefused("not_scheduled", "This broadcast is not scheduled.")
	with (
		patch.object(api, "_broadcast_row", return_value={"gateway": "G1"}),
		patch.object(api, "_broadcast_write_allowed", return_value=True),
		patch.object(schedule, "unschedule", side_effect=exc),
		patch.object(schedule, "_broadcast_audit") as audit,
	):
		out = fn("B1")
	assert out["success"] is False and out["error"] == "not_scheduled"
	audit.assert_not_called()


def test_unschedule_only_scheduled_returns_to_draft():
	db = MagicMock()
	db.get_value.return_value = "Running"
	with patch.object(schedule.frappe, "db", db, create=True), pytest.raises(start_gate.StartRefused):
		schedule.unschedule("B1")
	db.set_value.assert_not_called()
	db.get_value.return_value = "Scheduled"
	with patch.object(schedule.frappe, "db", db, create=True):
		assert schedule.unschedule("B1") == {"broadcast": "B1", "status": "Draft"}
	assert db.set_value.call_args.args[2] == {"status": "Draft", "scheduled_at": None, "scheduled_by": None}


def test_broadcast_audit_adds_comment_and_swallows_failure():
	doc = MagicMock()
	logger = MagicMock()
	with (
		patch.object(api_helpers.frappe, "session", MagicMock(user="a@x"), create=True),
		patch.object(api_helpers.frappe, "logger", return_value=logger, create=True),
		patch.object(api_helpers.frappe, "get_doc", return_value=doc, create=True),
	):
		api_helpers._broadcast_audit("B1", "scheduled", scheduled_at="T", empty=None)
		doc.add_comment.assert_called_once_with("Info", "scheduled by a@x: scheduled_at=T")
		doc.add_comment.side_effect = RuntimeError
		api_helpers._broadcast_audit("B1", "x")  # does not raise
	logger.warning.assert_called_once()


def test_template_requirements_none_when_template_missing():
	with patch("huf.ai.gateway_adapters.whatsapp_bridge._template_row", return_value=None):
		assert template_check.template_requirements("nope") is None
		assert template_check.template_requirements(None) is None


def test_template_check_samples_from_named_samples_then_components():
	guard = "huf.ai.gateway_adapters.whatsapp_template_guard.get_extra"
	with patch(guard, return_value={"named_samples": [{"name": "n", "example": "E"}, {"name": ""}, "x"]}):
		assert template_check._samples("A", "t", {}) == {"n": "E"}
	comps = [{"type": "body", "example": {"body_text": [["x", "y"]]}}, {"type": "HEADER"}]
	with patch(guard, return_value={"components_json": comps}):
		assert template_check._samples("A", "t", {}) == {"1": "x", "2": "y"}
	with patch(guard, side_effect=RuntimeError):
		assert template_check._samples("A", "t", {}) == {}
