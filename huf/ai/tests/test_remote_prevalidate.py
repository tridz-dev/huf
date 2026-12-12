"""Pre-park argument validation (RFS-087) and remote error capture (RFS-086). Mocked; no DB, no network."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
import asyncio

import pytest

from huf.ai import tool_confirmation as tc
from huf.ai.remote_site import approval, binding, policy, prevalidate

SERVER = "S1"
FP = policy.binding_fingerprint("CRED", "https://r.example/api/v2/mcp", "read_write", 1, "Customer")
FIELDS = [
	{"fieldname": "customer_name", "fieldtype": "Data", "reqd": 1},
	{"fieldname": "territory", "fieldtype": "Link", "options": "Territory", "reqd": 0},
	{"fieldname": "customer_group", "fieldtype": "Link", "options": "Customer Group", "reqd": 1, "default": "Individual"},
	{"fieldname": "sb", "fieldtype": "Section Break", "reqd": 1},
]


def _res(payload):
	return {"content": [{"type": "text", "text": json.dumps(payload)}], "isError": False}


def _remote(schema=None, counts=None, schema_error=False):
	counts = counts or {}

	async def fake(server, tool, arguments, **kw):
		if tool == "get_doctype_schema":
			if schema_error:
				return {"error": "boom", "success": False}
			return _res({"fields": schema if schema is not None else FIELDS})
		assert tool == "count_documents"
		return _res({"count": counts.get(arguments["filters"]["name"], 1)})

	return AsyncMock(side_effect=fake)


def _run(data, tool="create_document", **kw):
	prevalidate.clear_cache()
	args = {"doctype": "Customer", "data": data}
	if tool == "update_document":
		args["name"] = "C-1"
	return asyncio.run(prevalidate.prevalidate(object(), SERVER, tool, args, FP, execute=_remote(**kw)))


def test_missing_mandatory_field_is_rejected_with_clear_message():
	error, note = _run({"territory": "T"})
	assert "customer_name is required" in error and "customer_group" not in error and "sb" not in error
	assert note is None


def test_invalid_link_is_rejected():
	error, _ = _run({"customer_name": "X", "territory": "Nowhere"}, counts={"Nowhere": 0})
	assert 'territory "Nowhere" not found' in error


def test_update_does_not_demand_mandatory_fields_but_checks_links():
	assert _run({"territory": "T"}, tool="update_document") == (None, None)
	error, _ = _run({"territory": "Nowhere"}, tool="update_document", counts={"Nowhere": 0})
	assert error


def test_valid_call_passes():
	assert _run({"customer_name": "X", "territory": "T"}) == (None, None)


def test_schema_failure_fails_open_with_note():
	error, note = _run({}, schema_error=True)
	assert error is None and "could not be read" in note


def test_schema_is_cached_per_binding():
	prevalidate.clear_cache()
	remote = _remote()
	args = {"doctype": "Customer", "data": {"customer_name": "X"}}
	for _ in range(2):
		asyncio.run(prevalidate.prevalidate(object(), SERVER, "create_document", args, FP, execute=remote))
	assert [c.args[1] for c in remote.call_args_list].count("get_doctype_schema") == 1


def _agent():
	return SimpleNamespace(name="AG", get=lambda key, default=None: [])


def test_rejected_call_creates_no_confirmation_row():
	prevalidate.clear_cache()
	with patch.object(binding, "current_binding_fingerprint", return_value=("CRED", FP)), patch.object(
		binding, "managed_credential_of", return_value="CRED"
	), patch("huf.ai.mcp_client.execute_mcp_tool", new=_remote()), patch.object(tc, "park") as park:
		rejected, note = asyncio.run(
			approval.prevalidate_call(_agent(), SERVER, "create_document", {"doctype": "Customer", "data": {}})
		)
	park.assert_not_called()
	out = json.loads(rejected)
	assert out["success"] is False and "customer_name is required" in out["error"]


def test_valid_call_is_parked_and_note_is_passed_on():
	with patch.object(binding, "check_call", return_value=None), patch.object(
		binding, "current_binding_fingerprint", return_value=("CRED", FP)
	), patch.object(tc, "park", return_value={"type": "confirmation_request", "state": "pending"}) as park:
		out = json.loads(
			approval.park_call(_agent(), SERVER, "create_document", {"doctype": "Customer", "data": {"customer_name": "X"}},
				{}, "c1", note="Argument pre-check skipped: x")
		)
	park.assert_called_once()
	assert out["state"] == "pending" and out["prevalidation_note"].startswith("Argument pre-check skipped")


def test_remote_mandatory_error_after_approval_fills_error_column():
	stored = policy.bound_call(SERVER, "create_document", {"doctype": "Customer", "data": {}}, "CRED", FP)
	doc = SimpleNamespace(
		name="ATC-1", user="u@example.com", agent="AG", tool=policy.approval_tool_name("create_document"),
		raw_args=json.dumps(stored), state="approved", result="",
	)
	remote_result = {
		"content": [{"type": "text", "text": json.dumps({"exc_type": "MandatoryError", "message": "[Customer, x]: customer_name\nTraceback..."})}],
		"isError": True,
	}
	patches = (
		patch.object(approval, "_load_agent", return_value=_agent()),
		patch("huf.ai.agent.access.check_agent_access", return_value=True),
		patch.object(binding, "current_binding_fingerprint", return_value=("CRED", FP)),
		patch.object(binding, "server_allowed_for_agent", return_value=True),
	)
	with patches[0], patches[1], patches[2], patches[3], patch(
		"huf.ai.mcp_client.execute_mcp_tool", new=AsyncMock(return_value=remote_result)
	):
		res = approval.execute(doc, stored)
	assert res.success is False
	assert res.error.startswith("MandatoryError: ") and "Traceback" not in res.error and len(res.error) <= 300


def test_error_message_masks_secrets_and_truncates():
	msg = approval.remote_error_message({"isError": True, "content": [{"type": "text", "text": "Bad api_key: abc123 " + "x" * 500}]})
	assert "abc123" not in msg and len(msg) <= 500


def test_permission_denied_mapping_is_kept():
	res = {"isError": True, "content": [{"type": "text", "text": "PermissionError"}]}
	patches = (
		patch.object(approval, "_load_agent", return_value=_agent()),
		patch("huf.ai.agent.access.check_agent_access", return_value=True),
		patch.object(binding, "current_binding_fingerprint", return_value=("CRED", FP)),
		patch.object(binding, "server_allowed_for_agent", return_value=True),
	)
	stored = policy.bound_call(SERVER, "create_document", {"doctype": "Customer", "data": {}}, "CRED", FP)
	doc = SimpleNamespace(name="A", user="u", agent="AG", tool="x", raw_args=json.dumps(stored), state="approved", result="")
	with patches[0], patches[1], patches[2], patches[3], patch("huf.ai.mcp_client.execute_mcp_tool", new=AsyncMock(return_value=res)):
		out = approval.execute(doc, stored)
	assert out.success is False and "denied" in out.error


def test_count_documents_real_remote_shape_result_key():
	"""The live remote answers count_documents with {"result": N} (text and structuredContent)."""
	real = lambda n: {
		"content": [{"type": "text", "text": json.dumps({"result": n})}],
		"structuredContent": {"result": n},
		"isError": False,
	}
	assert prevalidate._count(real(0)) == 0
	assert prevalidate._count(real(3)) == 3
	text_only = {"content": [{"type": "text", "text": json.dumps({"result": 0})}], "isError": False}
	assert prevalidate._count(text_only) == 0


def test_link_to_doctype_outside_allowed_is_refused_not_skipped():
	prevalidate.clear_cache()
	remote = _remote(counts={"Nowhere": 1})
	args = {"doctype": "Customer", "data": {"customer_name": "X", "territory": "Anywhere"}}
	error, note = asyncio.run(
		prevalidate.prevalidate(object(), SERVER, "create_document", args, FP, execute=remote, allowed_doctypes="Customer")
	)
	assert 'territory "Anywhere"' in error and "outside this binding's allowed doctypes" in error
	assert note is None
	assert not any(c.args[1] == "count_documents" for c in getattr(remote, "call_args_list", []))


def test_link_to_allowed_doctype_still_verified():
	prevalidate.clear_cache()
	args = {"doctype": "Customer", "data": {"customer_name": "X", "territory": "Nowhere"}}
	error, _ = asyncio.run(
		prevalidate.prevalidate(object(), SERVER, "create_document", args, FP,
			execute=_remote(counts={"Nowhere": 0}), allowed_doctypes="Customer, Territory")
	)
	assert 'territory "Nowhere" not found' in error


def test_error_cap_is_single_500_constant():
	from huf.ai import tool_confirmation
	from huf.ai.remote_site import approval

	assert tool_confirmation.ERROR_CAP == 500
	out = approval.remote_error_message({"error": "x" * 900, "exc_type": None})
	assert len(out) == 500


def test_draft_override_for_needs_attention_server_gets_bad_key_text():
	from huf.ai.agent import agent_form_api

	ov = {"agent_mcp_server": [{"mcp_server": "localhost:Sales rep"}]}
	with patch("frappe.db.exists", return_value=True), patch("frappe.has_permission", return_value=False), patch.object(
		binding, "bad_key_message_for", return_value="The remote site rejected the key."
	):
		import frappe

		with pytest.raises(frappe.ValidationError, match="rejected the key"):
			agent_form_api._validate_draft_overrides(ov, _agent())
		with pytest.raises(frappe.ValidationError, match="was not found"):
			agent_form_api._validate_draft_overrides(ov)
