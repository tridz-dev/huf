"""run_report: the Huf-managed way to run a remote report. No network, no DB."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from huf.ai import mcp_client
from huf.ai.remote_site import binding, policy

RW = {"tool_mode": "read_write", "require_write_approval": 1}
RO = {"tool_mode": "read_only", "require_write_approval": 1}


def _mcp_result(payload, error=False):
	return {"content": [{"type": "text", "text": json.dumps(payload)}], "isError": error}


def test_run_report_is_read_tier_and_not_gated():
	assert not policy.is_write_tool("run_report")
	assert not policy.requires_approval("run_report", None, True)
	assert policy.check_managed_call(RO, "run_report") is None
	assert policy.check_managed_call(RW, "run_report") is None


def test_call_method_stays_refused():
	for tool in policy.CALL_METHOD_TOOLS:
		assert policy.check_managed_call(RW, tool, approved=True)


def test_parse_arguments_defaults_and_clamp():
	assert policy.parse_report_arguments({"report_name": "X"}) == ("X", {}, 100, None)
	assert policy.parse_report_arguments({"report_name": "X", "row_limit": 99999})[2] == policy.REPORT_ROW_MAX
	assert policy.parse_report_arguments({"report_name": "X", "filters": '{"a": 1}'})[1] == {"a": 1}
	assert policy.parse_report_arguments({})[3]
	assert policy.parse_report_arguments({"report_name": "X", "filters": [1]})[3]


def test_report_scope():
	assert policy.check_report_scope("Sales Invoice", "") is None
	assert policy.check_report_scope(None, "") is None
	assert policy.check_report_scope("Sales Invoice", "Sales Invoice, Customer") is None
	assert policy.check_report_scope("GL Entry", "Sales Invoice")
	assert policy.check_report_scope(None, "Sales Invoice")


def test_shape_caps_rows_with_note():
	payload = {"result": {"result": [{"a": i} for i in range(250)], "columns": [{"label": "A", "fieldname": "a", "fieldtype": "Int", "width": 9}]}}
	out = policy.shape_report_result("R", "Item", payload, 100)
	assert out["returned_rows"] == 100 and out["total_rows"] == 250 and out["truncated"]
	assert "100 of 250" in out["truncation_note"]
	assert out["columns"] == [{"label": "A", "fieldname": "a", "fieldtype": "Int"}]
	small = policy.shape_report_result("R", None, {"result": [[1]], "columns": []}, 100)
	assert not small["truncated"] and "truncation_note" not in small


def test_shape_flags_prepared_report():
	out = policy.shape_report_result("R", None, {"result": {"prepared_report": True, "status": "Queued"}}, 100)
	assert out["error_code"] == "prepared_report_unsupported"


def test_permission_text_is_mapped():
	assert policy.map_remote_error("You don't have access to Report: X")["error_code"] == "remote_permission_denied"


def _call(arguments, binding_row, calls_result, list_result=None, agent="A"):
	server = SimpleNamespace(name="S1", managed_by_credential="C1")
	list_result = list_result if list_result is not None else _mcp_result({"documents": [{"ref_doctype": "Sales Invoice", "report_type": "Script Report", "prepared_report": 0}]})

	async def fake_sdk(srv, tool, args, approved=False):
		fake_sdk.calls.append((tool, args))
		return list_result if tool == "list_documents" else calls_result

	fake_sdk.calls = []
	with patch.object(binding, "get_binding", return_value=binding_row), patch.object(
		mcp_client, "_execute_mcp_tool_via_sdk", new=fake_sdk
	):
		out = asyncio.run(mcp_client._run_managed_report(server, agent, arguments))
	return out, fake_sdk.calls


def test_runs_only_the_report_method_through_call_method():
	ok = _mcp_result({"result": {"result": [{"x": 1}], "columns": []}})
	out, calls = _call({"report_name": "Accounts Receivable", "filters": {"company": "C"}}, SimpleNamespace(allowed_doctypes="", allow_code_reports=1), ok)
	assert out["success"] and out["rows"] == [{"x": 1}] and out["ref_doctype"] == "Sales Invoice"
	run = [c for c in calls if c[0] == "call_method"]
	assert run == [("call_method", {"method": policy.REPORT_METHOD, "args": {"report_name": "Accounts Receivable", "filters": {"company": "C"}}})]
	assert {c[0] for c in calls} == {"list_documents", "call_method"}


def test_allowed_doctypes_blocks_before_running():
	out, calls = _call({"report_name": "R"}, SimpleNamespace(allowed_doctypes="Customer", allow_code_reports=1), _mcp_result({}))
	assert out["success"] is False and "allowed doctypes" in out["error"]
	assert all(c[0] != "call_method" for c in calls)


def test_unknown_report_metadata_fails_closed():
	empty = _mcp_result({"documents": []})
	for allowed in ("Customer", ""):
		out, calls = _call({"report_name": "R"}, SimpleNamespace(allowed_doctypes=allowed, allow_code_reports=1), _mcp_result({}), empty)
		assert out["success"] is False and "could not be determined" in out["error"]
		assert all(c[0] != "call_method" for c in calls)


def test_metadata_lookup_exception_fails_closed():
	server = SimpleNamespace(name="S1", managed_by_credential="C1")

	async def boom(srv, tool, args, approved=False):
		raise RuntimeError("network")

	row = SimpleNamespace(allowed_doctypes="", allow_code_reports=1)
	with patch.object(binding, "get_binding", return_value=row), patch.object(mcp_client, "_execute_mcp_tool_via_sdk", new=boom):
		out = asyncio.run(mcp_client._run_managed_report(server, "A", {"report_name": "R"}))
	assert out["success"] is False and "could not be determined" in out["error"]


def test_code_reports_refused_unless_binding_allows():
	for rtype in ("Query Report", "Script Report"):
		meta = _mcp_result({"documents": [{"ref_doctype": "Lead", "report_type": rtype, "prepared_report": 0}]})
		ok = _mcp_result({"result": {"result": [], "columns": []}})
		out, calls = _call({"report_name": "R"}, SimpleNamespace(allowed_doctypes="", allow_code_reports=0), ok, meta)
		assert out["success"] is False and out["error_code"] == "report_not_allowed"
		assert all(c[0] != "call_method" for c in calls)
		out, calls = _call({"report_name": "R"}, SimpleNamespace(allowed_doctypes="", allow_code_reports=1), ok, meta)
		assert out["success"] and any(c[0] == "call_method" for c in calls)


def test_report_builder_allowed_without_code_report_flag():
	out, _ = _rb_call(json.dumps({"fields": [["name", "Lead"]]}), rows=[{"name": "L1"}], binding_row=SimpleNamespace(allowed_doctypes="", allow_code_reports=0))
	assert out["success"]


def test_prepared_report_refused_without_running():
	prepared = _mcp_result({"documents": [{"ref_doctype": "Item", "report_type": "Script Report", "prepared_report": 1}]})
	out, calls = _call({"report_name": "R"}, SimpleNamespace(allowed_doctypes="", allow_code_reports=1), _mcp_result({}), prepared)
	assert out["error_code"] == "prepared_report_unsupported"
	assert all(c[0] != "call_method" for c in calls)


def _rb_call(rb_json, arguments=None, rows=None, binding_row=None, ref="Lead"):
	meta = _mcp_result({"documents": [{"ref_doctype": ref, "report_type": "Report Builder", "prepared_report": 0}]})
	server = SimpleNamespace(name="S1", managed_by_credential="C1")
	seen = []

	async def fake_sdk(srv, tool, args, approved=False):
		seen.append((tool, args))
		if tool == "get_document":
			return _mcp_result({"name": "R", "ref_doctype": ref, "json": rb_json})
		if tool == "list_documents" and args.get("doctype") == "Report":
			return meta
		if tool == "list_documents":
			return _mcp_result({"documents": rows or []})
		raise AssertionError(tool)

	with patch.object(binding, "get_binding", return_value=binding_row or SimpleNamespace(allowed_doctypes="")), patch.object(
		mcp_client, "_execute_mcp_tool_via_sdk", new=fake_sdk
	):
		out = asyncio.run(mcp_client._run_managed_report(server, "A", arguments or {"report_name": "R"}))
	return out, seen


def test_report_builder_runs_as_list_documents_not_query_report():
	rb = json.dumps({
		"fields": [["name", "Lead"], ["lead_name", "Lead"], ["territory", "Lead"]],
		"filters": [["Lead", "status", "=", "Open", False]],
		"order_by": "`tabLead`.`modified` desc",
	})
	out, seen = _rb_call(rb, rows=[{"name": "L1", "lead_name": "A", "territory": "T"}])
	assert out["success"] and out["rows"] == [{"name": "L1", "lead_name": "A", "territory": "T"}]
	assert out["report_type"] == "Report Builder" and not out["truncated"]
	assert all(t != "call_method" for t, _ in seen)
	assert seen[-1] == ("list_documents", {
		"doctype": "Lead", "fields": ["name", "lead_name", "territory"], "limit": 101,
		"filters": [["status", "=", "Open"]], "order_by": "modified desc",
	})


def test_report_builder_row_cap_and_model_filters():
	rb = json.dumps({"fields": [["name", "Lead"]]})
	out, seen = _rb_call(rb, {"report_name": "R", "row_limit": 2, "filters": {"status": "Open"}}, rows=[{"name": i} for i in range(3)])
	assert out["truncated"] and out["returned_rows"] == 2 and "truncation_note" in out
	assert seen[-1][1]["limit"] == 3 and seen[-1][1]["filters"] == [["status", "=", "Open"]]


def test_report_builder_unsupported_constructs():
	for bad in (
		{"fields": [["name", "Lead"]], "group_by": "`tabLead`.`territory`"},
		{"fields": [["name", "Lead"]], "add_totals_row": 1},
		{"fields": [["qty", "Item Child"]]},
		{"fields": [{"fieldname": "x", "aggregate": "Sum"}]},
		{"fields": [["name", "Lead"]], "filters": [["Lead", "status", "weird", 1, 0]]},
		{"fields": ["junk"]},
		{"fields": [["name", "Lead"]], "order_by": "name; drop table x"},
	):
		out, seen = _rb_call(json.dumps(bad))
		assert out["error_code"] == "unsupported_report_definition", bad
		assert all(t not in ("call_method",) and not (t == "list_documents" and a["doctype"] != "Report") for t, a in seen)
	out, _ = _rb_call("not json")
	assert out["error_code"] == "unsupported_report_definition"


def test_report_builder_keeps_allowed_doctypes_enforcement():
	out, seen = _rb_call(json.dumps({"fields": [["name", "Lead"]]}), binding_row=SimpleNamespace(allowed_doctypes="Customer"))
	assert out["success"] is False and "allowed doctypes" in out["error"]
	assert all(t != "get_document" for t, _ in seen)


def test_report_builder_remote_denial_is_mapped():
	meta = _mcp_result({"documents": [{"ref_doctype": "Lead", "report_type": "Report Builder", "prepared_report": 0}]})
	server = SimpleNamespace(name="S1", managed_by_credential="C1")

	async def fake_sdk(srv, tool, args, approved=False):
		if tool == "list_documents":
			return meta
		return {"content": [{"type": "text", "text": "You don't have access to Report: R"}], "isError": True}

	with patch.object(binding, "get_binding", return_value=SimpleNamespace(allowed_doctypes="")), patch.object(
		mcp_client, "_execute_mcp_tool_via_sdk", new=fake_sdk
	):
		out = asyncio.run(mcp_client._run_managed_report(server, "A", {"report_name": "R"}))
	assert out["error_code"] == "remote_permission_denied"


def test_query_report_carries_user_permission_warning():
	q = _mcp_result({"documents": [{"ref_doctype": "Lead", "report_type": "Query Report", "prepared_report": 0}]})
	out, _ = _call({"report_name": "R"}, SimpleNamespace(allowed_doctypes="", allow_code_reports=1), _mcp_result({"result": {"result": [], "columns": []}}), q)
	assert out["report_type"] == "Query Report" and "User Permissions" in out["warning"]
	script = _mcp_result({"documents": [{"ref_doctype": "Lead", "report_type": "Script Report", "prepared_report": 0}]})
	out2, _ = _call({"report_name": "R"}, SimpleNamespace(allowed_doctypes=""), _mcp_result({"result": {"result": [], "columns": []}}), script)
	assert "warning" not in out2


def test_remote_denial_is_mapped():
	denied = _mcp_result("You don't have access to Report: X", error=True)
	denied["content"][0]["text"] = "You don't have access to Report: X"
	out, _ = _call({"report_name": "X"}, SimpleNamespace(allowed_doctypes="", allow_code_reports=1), denied)
	assert out["error_code"] == "remote_permission_denied"


def test_execute_mcp_tool_routes_run_report_and_still_refuses_call_method():
	server = SimpleNamespace(name="S1", managed_by_credential="C1", enabled=1)
	agent = object()
	with patch.object(mcp_client.frappe, "has_permission", return_value=True), patch.object(
		mcp_client.frappe, "get_doc", return_value=server
	), patch.object(mcp_client, "_is_tool_read_only", return_value=False), patch.object(
		binding, "check_call", return_value=None
	), patch.object(mcp_client, "_run_managed_report", new=AsyncMock(return_value={"success": True})) as run:
		out = asyncio.run(mcp_client.execute_mcp_tool("S1", "run_report", {"report_name": "R"}, agent=agent))
	assert out == {"success": True} and run.await_count == 1
	with patch.object(mcp_client.frappe, "has_permission", return_value=True), patch.object(
		mcp_client.frappe, "get_doc", return_value=server
	), patch.object(mcp_client, "_is_tool_read_only", return_value=False), patch.object(
		binding, "get_binding", return_value=SimpleNamespace(tool_mode="read_write", require_write_approval=1, allowed_doctypes="")
	), patch.object(binding, "server_allowed_for_agent", return_value=True):
		out = asyncio.run(mcp_client.execute_mcp_tool("S1", "call_method", {"method": "frappe.desk.query_report.run"}, approved=True, agent=agent))
	assert out["success"] is False


def test_report_permission_text_variants_are_mapped():
	assert policy.map_remote_error("You don't have permission to get a report on: Customer")["error_code"] == "remote_permission_denied"


def test_call_method_tools_hidden_from_model_on_managed_bindings():
	rows = [
		SimpleNamespace(tool_name=n, enabled=1, description="", parameters="{}", requires_approval=0)
		for n in ("list_documents", "call_method", "call_document_method", "update_document")
	]
	server = SimpleNamespace(name="S1", managed_by_credential="C1", enabled=1, tools=rows, tool_namespace="", server_name="S1")
	agent = SimpleNamespace(agent_mcp_server=[SimpleNamespace(mcp_server="S1", enabled=1)])
	with patch.object(mcp_client.frappe, "get_doc", return_value=server), patch.object(
		binding, "server_allowed_for_agent", return_value=True
	), patch.object(binding, "get_binding", return_value=SimpleNamespace(tool_mode="read_write", require_write_approval=1)):
		names = {t.name for t in mcp_client.create_mcp_tools(agent)}
	assert any("run_report" in n for n in names) and any("list_documents" in n for n in names)
	assert not any("call_method" in n or "call_document_method" in n for n in names)
