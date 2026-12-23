# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Audit events for the published-capability gateway (T07-PR11).

One structured line per discover, invoke, deny, approval request and execution goes to the
``huf.mcp_capabilities`` logger (``logs/huf.mcp_capabilities.log`` on the bench). Events carry
who, which client, which capability, the outcome and a hash of the arguments; never the
arguments themselves, outputs, keys or tokens. Page events add the page, its revision and digest. The approval itself is also recorded on its
``Agent Tool Confirmation`` row (requester, decider, times, args hash, outcome).
"""

from __future__ import annotations

import json
import logging

import frappe

LOGGER = "huf.mcp_capabilities"
EVENTS = frozenset(
	{
		"discover",
		"invoke",
		"deny",
		"approval_requested",
		"approval_rejected",
		"executed",
		"failed",
		"replay",
		"skills_list",
		"skill_read",
		"skill_skipped",
		"page_validate",
		"page_create",
		"page_patch",
		"page_publish",
	}
)


def audit_logger() -> logging.Logger:
	"""The audit logger, forced to INFO. Frappe's default level is WARNING on a dev server and ERROR
	in production, which silently dropped every audit line (they are all INFO)."""
	logger = frappe.logger(LOGGER, allow_site=True)
	if not logger.isEnabledFor(logging.INFO):
		logger.setLevel(logging.INFO)
	return logger


def emit(event: str, context=None, *, capability: str | None = None, **detail) -> dict:
	"""Write one audit event and return it (tests read the return value). Never raises."""
	from huf.ai.external.capabilities import caller_client

	record = {"event": event if event in EVENTS else "invoke", "capability": capability}
	try:
		if context is not None:
			client = caller_client(context)
			record.update(
				user=context.user,
				auth_mode=getattr(context.auth_mode, "value", context.auth_mode),
				client_type=client[0] if client else None,
				client_ref=client[1] if client else None,
				request_id=getattr(context, "request_id", None),
			)
		record.update({k: v for k, v in detail.items() if v is not None})
		audit_logger().info(json.dumps(record, default=str, sort_keys=True))
	except Exception:  # noqa: BLE001 - an audit failure must never change the call's outcome
		record["audit_write_failed"] = True
	return record
