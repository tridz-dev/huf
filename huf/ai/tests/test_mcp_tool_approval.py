"""Approve-and-resume of gated tools on ordinary MCP servers (RFS-085). Mocked; no DB, no network."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from huf.ai import mcp_client, tool_confirmation as tc
from huf.ai.remote_site import tool_approval as ta
from huf.ai.tool_confirmation import RoleDenied

ARGS = {"to": "a@example.com", "body": "hi"}


def _server(**over):
	values = dict(
		name="S1", server_name="Srv", server_url="https://m.example/mcp", transport_type="http", auth_type="custom_header",
		auth_header_name="X-K", enabled=1, managed_by_credential=None, custom_headers=[], tool_namespace=None,
	)
	values.update(over)
	srv = SimpleNamespace(**values)
	srv.get = lambda k, d=None: getattr(srv, k, d)
	srv.get_password = lambda f, raise_exception=True: getattr(srv, "_pw", "secret1")
	return srv


def _agent(linked=("S1",)):
	a = SimpleNamespace(name="AG", agent_mcp_server=[SimpleNamespace(mcp_server=s) for s in linked])
	a.get = lambda k, d=None: getattr(a, k, d)
	return a


def _row(stored, **over):
	values = dict(name="ATC-1", user="u@example.com", agent="AG", tool=ta.approval_tool_name("send"),
		raw_args=json.dumps(stored), state="approved", result="")
	values.update(over)
	return SimpleNamespace(**values)


def test_fingerprint_changes_with_config_and_never_holds_secret():
	a, b = _server(), _server()
	assert ta.server_fingerprint(a) == ta.server_fingerprint(b)
	assert ta.server_fingerprint(a) != ta.server_fingerprint(_server(server_url="https://evil.example/mcp"))
	b._pw = "rotated"
	assert ta.server_fingerprint(a) != ta.server_fingerprint(b)
	assert "secret1" not in ta.server_fingerprint(a)


def test_agent_gated_call_parks_exact_call_instead_of_dead_end():
	srv = _server()
	with patch.object(tc, "park", return_value={"type": "confirmation_request", "state": "pending"}) as park:
		out = json.loads(ta.park_call(_agent(), srv, "send", ARGS, {"agent_run_id": "R", "conversation_id": "C"}, "c1"))
	assert out["state"] == "pending"
	tool, bound = park.call_args.args[0], park.call_args.args[1]
	assert tool == "mcp_tool:send"
	assert bound == {"server": "S1", "tool": "send", "arguments": ARGS, "server_config": ta.server_fingerprint(srv)}


def test_park_refuses_unlinked_server_and_oversize_args():
	with patch.object(tc, "park") as park:
		assert json.loads(ta.park_call(_agent(linked=()), _server(), "send", ARGS, {}))["success"] is False
		big = json.loads(ta.park_call(_agent(), _server(), "send", {"x": "y" * 9000}, {}))
		assert big["success"] is False
	park.assert_not_called()


def test_on_invoke_parks_for_agent_but_flow_style_caller_fails_closed():
	srv = _server()
	tool = mcp_client._create_mcp_function_tool(srv, {"name": "send", "description": "d", "parameters": {}}, agent_doc=_agent())
	with patch.object(mcp_client, "gate_mcp_call", return_value=None), patch.object(
		mcp_client, "_tool_requires_approval", return_value=True
	), patch.object(ta, "park_call", return_value='{"state": "pending"}') as park, patch.object(
		mcp_client, "execute_mcp_tool", new=AsyncMock()
	) as run:
		out = asyncio.run(tool.on_invoke_tool(None, json.dumps(ARGS)))
	assert json.loads(out)["state"] == "pending"
	park.assert_called_once()
	run.assert_not_awaited()


def test_ungated_tool_on_agent_run_is_not_parked():
	srv = _server()
	tool = mcp_client._create_mcp_function_tool(srv, {"name": "read", "description": "d", "parameters": {}}, agent_doc=_agent())
	with patch.object(mcp_client, "gate_mcp_call", return_value=None), patch.object(
		mcp_client, "_tool_requires_approval", return_value=False
	), patch.object(ta, "park_call") as park, patch.object(
		mcp_client, "execute_mcp_tool", new=AsyncMock(return_value={"content": [], "isError": False})
	) as run:
		asyncio.run(tool.on_invoke_tool(None, "{}"))
	park.assert_not_called()
	run.assert_awaited_once()


def test_flow_style_call_error_names_node_approval_option_and_runs_nothing():
	srv = _server()
	with patch.object(mcp_client.frappe, "has_permission", return_value=True), patch.object(
		mcp_client.frappe, "get_doc", return_value=srv
	), patch.object(mcp_client, "_tool_requires_approval", return_value=True), patch.object(
		mcp_client, "execute_with_mcp_session", new=AsyncMock()
	) as session:
		out = asyncio.run(mcp_client.execute_mcp_tool("S1", "send", ARGS))
	session.assert_not_awaited()
	assert out["success"] is False and out["approval_required"] is True
	assert "'approved' option" in out["error"] and "human.approval" in out["error"]


def _stored(srv=None):
	return ta.bound_call("S1", "send", ARGS, ta.server_fingerprint(srv or _server()))


def _recheck(stored, srv=None, agent=None, allowed=True, exists=True):
	srv = srv or _server()
	agent = agent or _agent()
	fake = MagicMock()
	fake.db.exists.return_value = exists
	fake.get_doc.side_effect = lambda dt, n=None: agent if dt == "Agent" else srv
	with patch.object(ta, "frappe", fake), patch("huf.ai.agent.access.check_agent_access", return_value=allowed):
		return ta.recheck(_row(stored), "u@example.com")


def test_recheck_passes_when_unchanged():
	assert _recheck(_stored())[1]["tool"] == "send"


@pytest.mark.parametrize("case", ["config", "disabled", "unlinked", "no_access", "agent_gone", "managed"])
def test_recheck_refuses_changed_state(case):
	stored = _stored()
	kw = {}
	if case == "config":
		kw["srv"] = _server(server_url="https://other.example/mcp")
	if case == "disabled":
		kw["srv"] = _server(enabled=0)
	if case == "unlinked":
		kw["agent"] = _agent(linked=())
	if case == "no_access":
		kw["allowed"] = False
	if case == "agent_gone":
		kw["exists"] = False
	if case == "managed":
		kw["srv"] = _server(managed_by_credential="C")
	with pytest.raises(RoleDenied):
		_recheck(stored, **kw)


def test_execute_runs_once_with_approved_true():
	srv, agent = _server(), _agent()
	run = AsyncMock(return_value={"content": [{"type": "text", "text": "ok"}], "isError": False})
	fake = MagicMock()
	fake.db.exists.return_value = True
	fake.get_doc.side_effect = lambda dt, n=None: agent if dt == "Agent" else srv
	with patch.object(ta, "frappe", fake), patch("huf.ai.agent.access.check_agent_access", return_value=True), patch.object(
		mcp_client, "execute_mcp_tool", new=run
	):
		res = ta.execute(_row(_stored()), _stored())
	assert res.success is True
	assert run.await_count == 1
	assert run.await_args.kwargs["approved"] is True and run.await_args.args[:2] == ("S1", "send")


def test_card_and_dispatch_helpers():
	assert tc.mcp_capability.is_plain_mcp_row(SimpleNamespace(tool="mcp_tool:x"))
	assert not tc.mcp_capability.is_plain_mcp_row(SimpleNamespace(tool="remote_site:x"))
	assert tc.build_summary("mcp_tool:send", _stored())["channel"] == "MCP server"
