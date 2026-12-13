"""Run-time gate for managed remote-site servers in execute_mcp_tool (G4 must-fix 2). No network, no DB."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from huf.ai import mcp_client
from huf.ai.remote_site import binding, policy

RW = {"tool_mode": "read_write", "require_write_approval": 1}
RO = {"tool_mode": "read_only", "require_write_approval": 1}


def test_no_binding_is_refused():
	assert policy.check_managed_call(None, "get_document")


def test_read_only_binding_hides_writes_but_allows_reads():
	assert policy.check_managed_call(RO, "update_document")
	assert policy.check_managed_call(RO, "get_document") is None


@pytest.mark.parametrize("approved", [False, True])
def test_call_method_never_runs_even_when_approved(approved):
	for tool in policy.CALL_METHOD_TOOLS:
		assert policy.check_managed_call(RW, tool, approved=approved)
		assert policy.check_managed_call({**RW, "require_write_approval": 0}, tool, approved=approved)


def test_plain_write_needs_approval_unless_binding_lowers_gate():
	assert policy.check_managed_call(RW, "update_document")
	assert policy.check_managed_call(RW, "update_document", approved=True) is None
	assert policy.check_managed_call({**RW, "require_write_approval": 0}, "update_document") is None


def _run(agent, tool="get_document", approved=False):
	server = SimpleNamespace(name="S1", managed_by_credential="C1")
	with patch.object(mcp_client.frappe, "has_permission", return_value=True), patch.object(
		mcp_client.frappe, "get_doc", return_value=server
	), patch.object(mcp_client, "_is_tool_read_only", return_value=False), patch.object(
		mcp_client, "_execute_mcp_tool_via_sdk", new=AsyncMock(return_value={"ok": 1})
	) as sdk:
		out = asyncio.run(mcp_client.execute_mcp_tool("S1", tool, {}, approved=approved, agent=agent))
	return out, sdk


def test_managed_server_without_agent_is_refused_even_when_approved():
	out, sdk = _run(None, approved=True)
	assert out["success"] is False
	sdk.assert_not_awaited()


def test_managed_server_with_unbound_agent_is_refused():
	with patch.object(binding, "server_allowed_for_agent", return_value=False):
		out, sdk = _run(object())
	assert out["success"] is False
	sdk.assert_not_awaited()


def test_managed_call_method_refused_with_approved_true():
	row = SimpleNamespace(tool_mode="read_write", require_write_approval=0)
	with patch.object(binding, "server_allowed_for_agent", return_value=True), patch.object(
		binding, "get_binding", return_value=row
	):
		out, sdk = _run(object(), tool="call_method", approved=True)
	assert out["success"] is False
	sdk.assert_not_awaited()


def test_managed_read_with_valid_binding_runs():
	row = SimpleNamespace(tool_mode="read_only", require_write_approval=1)
	with patch.object(binding, "server_allowed_for_agent", return_value=True), patch.object(
		binding, "get_binding", return_value=row
	):
		out, sdk = _run(object())
	assert out == {"ok": 1}
	sdk.assert_awaited_once()


def test_disabled_managed_server_is_refused():
	server = SimpleNamespace(name="S1", managed_by_credential="C1", enabled=0)
	with patch.object(mcp_client.frappe, "has_permission", return_value=True), patch.object(
		mcp_client.frappe, "get_doc", return_value=server
	), patch.object(mcp_client, "_execute_mcp_tool_via_sdk", new=AsyncMock(return_value={"ok": 1})) as sdk:
		out = asyncio.run(mcp_client.execute_mcp_tool("S1", "get_document", {}, agent=object()))
	assert out["success"] is False
	sdk.assert_not_awaited()


def _denied_run(agent, probe):
	with patch.object(mcp_client.frappe, "has_permission", return_value=False), patch.object(
		binding, "managed_credential_of", return_value="C1"
	), patch.object(binding, "enabled_bound_credentials", return_value={"C1"}), patch.object(
		binding.frappe.db, "get_value", return_value=probe
	):
		return asyncio.run(mcp_client.execute_mcp_tool("S1", "get_document", {}, agent=agent))


def test_needs_attention_bad_key_keeps_plain_message_on_every_call():
	from huf.api.remote_sites import friendly_message

	probe = {"probe_reasons": "bad_key", "revoked": 0}
	for _ in range(3):
		out = _denied_run(object(), probe)
		assert out == {"error": friendly_message("bad_key"), "success": False}


def test_other_denials_stay_permission_denied():
	for probe in ({"probe_reasons": "", "revoked": 0}, {"probe_reasons": "bad_key", "revoked": 1}):
		assert "Permission denied" in _denied_run(object(), probe)["error"]
	assert "Permission denied" in _denied_run(None, {"probe_reasons": "bad_key", "revoked": 0})["error"]
