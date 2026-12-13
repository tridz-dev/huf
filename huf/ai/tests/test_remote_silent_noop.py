"""Silent no-op detection after a managed update_document (RFS-061). No network, no DB."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from huf.ai import mcp_client

ARGS = {"doctype": "ToDo", "name": "T1", "data": {"status": "Closed"}}
WRITE_OK = {"content": [{"type": "text", "text": "ok"}], "isError": False}


def _doc(**fields):
	return {"content": [{"type": "text", "text": json.dumps({"data": fields})}], "isError": False}


def _run(sdk_side_effect):
	server = SimpleNamespace(name="S1", managed_by_credential="C1")
	sdk = AsyncMock(side_effect=sdk_side_effect)
	with patch.object(mcp_client.frappe, "has_permission", return_value=True), patch.object(
		mcp_client.frappe, "get_doc", return_value=server
	), patch.object(mcp_client, "_is_tool_read_only", return_value=False), patch(
		"huf.ai.remote_site.binding.check_call", return_value=None
	), patch.object(mcp_client, "_execute_mcp_tool_via_sdk", new=sdk):
		out = asyncio.run(mcp_client.execute_mcp_tool("S1", "update_document", ARGS, approved=True, agent=object()))
	return out, sdk


def test_changed_fields_pass_through():
	out, sdk = _run([WRITE_OK, _doc(status="Closed")])
	assert out == WRITE_OK
	assert sdk.await_args_list[1].args[1] == "get_document"


def test_unchanged_fields_are_flagged():
	out, _ = _run([WRITE_OK, _doc(status="Open")])
	assert out["success"] is False and out["code"] == "silent_noop"
	assert out["fields"] == ["status"] and "status" in out["error"]


def test_readback_failure_keeps_write_result_and_reports():
	out, _ = _run([WRITE_OK, RuntimeError("boom secret-token")])
	assert out["content"] == WRITE_OK["content"] and out.get("readback_warning")
	assert "secret-token" not in json.dumps(out)


def test_unreadable_readback_reported():
	out, _ = _run([WRITE_OK, {"error": "denied", "success": False}])
	assert out.get("readback_warning") and out.get("code") != "silent_noop"


def test_failed_write_is_not_read_back():
	out, sdk = _run([{"error": "nope", "success": False}])
	assert out["error"] == "nope"
	assert sdk.await_count == 1


def _schema(*fields):
	return {"content": [{"type": "text", "text": json.dumps({"data": {"fields": list(fields)}})}], "isError": False}


def test_unchanged_link_field_blames_value_not_permission():
	schema = _schema({"fieldname": "status", "fieldtype": "Link", "options": "Status"})
	out, sdk = _run([WRITE_OK, _doc(status="Open"), schema])
	assert out["code"] == "silent_noop" and out["fields"] == ["status"]
	assert "not accepted" in out["error"] and "permission" not in out["error"]
	assert sdk.await_args_list[2].args[1] == "get_doctype_schema"


def test_unchanged_non_link_field_still_mentions_permission():
	schema = _schema({"fieldname": "status", "fieldtype": "Select"})
	out, _ = _run([WRITE_OK, _doc(status="Open"), schema])
	assert "permission" in out["error"] and "not accepted" not in out["error"]


def test_schema_failure_falls_back_to_permission_message():
	out, _ = _run([WRITE_OK, _doc(status="Open"), RuntimeError("x")])
	assert "permission" in out["error"]
