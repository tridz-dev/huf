"""Managed remote-site runtime helpers for huf.ai.mcp_client (report runs, read-back checks, pinned client).

mcp_client re-exports these names; calls into the SDK layer go through the mcp_client module at call time
so patching ``mcp_client._execute_mcp_tool_via_sdk`` keeps working.
"""

from __future__ import annotations

import logging



def _mc():
    from huf.ai import mcp_client

    return mcp_client


async def _run_managed_report(mcp_server, agent, arguments):
    """Huf-managed run_report: runs ONLY frappe.desk.query_report.run through the bound credential's pinned
    client (call_method itself stays refused), after checking the report's ref_doctype against the binding's
    allowed_doctypes. Prepared Reports are refused up front (running one would queue a remote background job).
    """
    from huf.ai.remote_site import binding as remote_binding_mod
    from huf.ai.remote_site import policy

    name, filters, row_limit, error = policy.parse_report_arguments(arguments)
    if error:
        return {"error": error, "success": False}
    row = remote_binding_mod.get_binding(agent, mcp_server.name)
    allowed = getattr(row, "allowed_doctypes", None) if row else None
    allow_code = bool(getattr(row, "allow_code_reports", 0)) if row else False

    ref_doctype, prepared, report_type = None, False, None
    try:
        meta = await _mc()._execute_mcp_tool_via_sdk(
            mcp_server,
            "list_documents",
            {"doctype": "Report", "filters": {"name": name}, "fields": ["ref_doctype", "report_type", "prepared_report"], "limit": 1},
            approved=True,
        )
        payload = _readback_document(meta) or {}
        docs = payload.get("documents") if isinstance(payload.get("documents"), list) else []
        if docs and isinstance(docs[0], dict):
            ref_doctype = docs[0].get("ref_doctype")
            prepared = bool(docs[0].get("prepared_report"))
            report_type = docs[0].get("report_type")
    except Exception:
        ref_doctype, prepared, report_type = None, False, None
    refusal = policy.check_report_type(report_type, ref_doctype, allow_code)
    if refusal:
        return {"error": refusal, "success": False, "error_code": "report_not_allowed"}
    refusal = policy.check_report_scope(ref_doctype, allowed)
    if refusal:
        return {"error": refusal, "success": False}
    if prepared:
        return {
            "error": "This is a Prepared Report (generated in the background on the remote site). run_report does not support it.",
            "success": False,
            "error_code": "prepared_report_unsupported",
        }

    if report_type == policy.REPORT_BUILDER:
        return await _run_report_builder(mcp_server, name, ref_doctype, filters, row_limit)

    raw = await _mc()._execute_mcp_tool_via_sdk(
        mcp_server,
        "call_method",
        {"method": policy.REPORT_METHOD, "args": {"report_name": name, "filters": filters}},
        approved=True,
    )
    if isinstance(raw, dict) and (raw.get("error") or raw.get("success") is False):
        return raw
    if isinstance(raw, dict) and raw.get("isError"):
        text = " ".join(
            p.get("text", "") for p in raw.get("content") or [] if isinstance(p, dict) and p.get("type") == "text"
        )
        return policy.map_remote_error(text) or {"error": text or "The report failed.", "success": False}
    shaped = policy.shape_report_result(name, ref_doctype, _readback_document(raw), row_limit, report_type)
    if isinstance(shaped, dict) and shaped.get("success"):
        _audit_code_report(mcp_server, agent, name, report_type, shaped)
    return shaped


def _audit_code_report(mcp_server, agent, report_name, report_type, shaped):
    """Audit line for a code report run: report, binding, row count. Never the data."""
    try:
        count = shaped.get("total_rows") if isinstance(shaped, dict) else None
        logger = _mc().frappe.logger("huf.remote_site.audit")
        # Frappe loggers default to WARNING/ERROR, which would silently drop this INFO audit line (RFS-097).
        if hasattr(logger, "isEnabledFor") and not logger.isEnabledFor(logging.INFO):
            logger.setLevel(logging.INFO)
        logger.info(
            "code_report_run report=%s type=%s agent=%s server=%s credential=%s rows=%s user=%s",
            report_name, report_type, getattr(agent, "name", agent), mcp_server.name,
            getattr(mcp_server, "managed_by_credential", None), count, _mc().frappe.session.user,
        )
    except Exception:
        pass


async def _run_report_builder(mcp_server, name, ref_doctype, filters, row_limit):
    """Report Builder reports are not run by query_report.run (it returns nothing for them). Read the
    saved definition with get_document and run it as list_documents through the same pinned path, so the
    connected user's permissions and User Permissions apply."""
    from huf.ai.remote_site import policy

    doc_result = await _mc()._execute_mcp_tool_via_sdk(
        mcp_server, "get_document", {"doctype": "Report", "name": name}, approved=True
    )
    if isinstance(doc_result, dict) and (doc_result.get("error") or doc_result.get("success") is False):
        return doc_result
    if isinstance(doc_result, dict) and doc_result.get("isError"):
        text = " ".join(
            p.get("text", "") for p in doc_result.get("content") or [] if isinstance(p, dict) and p.get("type") == "text"
        )
        return policy.map_remote_error(text) or {"error": text or "The report could not be read.", "success": False}
    doc = _readback_document(doc_result)
    if not doc:
        return {
            "success": False,
            "error_code": "unsupported_report_definition",
            "error": "The report definition could not be read, so it cannot be run. Use list_documents instead.",
        }
    args, err = policy.build_report_builder_query(doc.get("json"), doc.get("ref_doctype") or ref_doctype, filters, row_limit)
    if err:
        return err
    raw = await _mc()._execute_mcp_tool_via_sdk(mcp_server, "list_documents", args, approved=True)
    if isinstance(raw, dict) and (raw.get("error") or raw.get("success") is False):
        return raw
    if isinstance(raw, dict) and raw.get("isError"):
        text = " ".join(
            p.get("text", "") for p in raw.get("content") or [] if isinstance(p, dict) and p.get("type") == "text"
        )
        return policy.map_remote_error(text) or {"error": text or "The report failed.", "success": False}
    payload = _readback_document(raw) or {}
    rows = payload.get("documents")
    if rows is None:
        rows = payload.get("data")
    return policy.shape_report_builder_result(name, args["doctype"], args, rows, row_limit)


def _readback_document(result) -> dict | None:
    """Pull the document dict out of a get_document MCP result, or None if unreadable."""
    import json

    if not isinstance(result, dict) or result.get("error") or result.get("success") is False or result.get("isError"):
        return None
    payload = result.get("structuredContent")
    if not isinstance(payload, dict):
        payload = None
        for part in result.get("content") or []:
            if isinstance(part, dict) and part.get("type") == "text":
                try:
                    payload = json.loads(part.get("text") or "")
                except ValueError:
                    return None
                break
    if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
        payload = payload["data"]
    return payload if isinstance(payload, dict) else None


async def _unchanged_link_fields(mcp_server, doctype, unchanged):
    """Names among ``unchanged`` that are Link fields per the doctype schema (empty when unreadable)."""
    from huf.ai.remote_site.prevalidate import parse_schema_fields

    try:
        schema = await _mc()._execute_mcp_tool_via_sdk(
            mcp_server, "get_doctype_schema", {"doctype": doctype}, approved=True
        )
        fields = parse_schema_fields(schema) or []
    except Exception:
        return []
    links = {f.get("fieldname") for f in fields if f.get("fieldtype") in ("Link", "Dynamic Link")}
    return [f for f in unchanged if f in links]


async def _check_silent_noop(mcp_server, arguments, write_result):
    """After a successful managed update_document, read the document back (same pinned client and
    binding policy as any call) and fail closed when claimed fields did not change (RFS-061).

    A read-back failure never masks the write result: it is returned with a
    ``readback_warning`` so the caller can see the write was not verified."""
    from huf.ai.remote_site import policy

    args = arguments if isinstance(arguments, dict) else {}
    requested = args.get("data") or args.get("values") or args.get("fields") or {}
    if not isinstance(requested, dict) or not requested or not args.get("doctype") or not args.get("name"):
        return write_result
    warning = "The change was sent but could not be verified by reading the document back."
    try:
        read = await _mc()._execute_mcp_tool_via_sdk(
            mcp_server, "get_document", {"doctype": args["doctype"], "name": args["name"]}, approved=True
        )
        document = _readback_document(read)
    except Exception:
        document = None
    if document is None:
        if isinstance(write_result, dict):
            return {**write_result, "readback_warning": warning}
        return {"result": write_result, "readback_warning": warning}
    unchanged = policy.detect_silent_noop(requested, document)
    if unchanged:
        link_fields = await _unchanged_link_fields(mcp_server, args["doctype"], unchanged)
        other = [f for f in unchanged if f not in link_fields]
        message = "The remote site accepted the update but did not change: " + ", ".join(
            str(f) for f in unchanged
        ) + "."
        if link_fields:
            message += (
                " The value was not accepted (invalid link or value) for: "
                + ", ".join(link_fields) + "."
            )
        if other:
            message += " You may not have permission to edit: " + ", ".join(str(f) for f in other) + "."
        return {
            "error": message,
            "success": False,
            "code": "silent_noop",
            "fields": unchanged,
        }
    return write_result


def _remote_site_verify(mcp_server) -> bool:
    """TLS verification follows the Remote Site behind a managed server (default on)."""
    credential = getattr(mcp_server, "managed_by_credential", None)
    site = _mc().frappe.db.get_value("Remote Credential", credential, "site") if credential else None
    if not site:
        return True
    from huf.ai.outbound.ssrf import effective_tls_verify

    return effective_tls_verify(_mc().frappe.db.get_value("Remote Site", site, "tls_verify"))
