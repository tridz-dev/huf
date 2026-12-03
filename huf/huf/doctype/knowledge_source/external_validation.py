"""Validation of the External HTTP and External MCP Knowledge Source settings."""

import json

import frappe
from frappe import _


def http(doc):
	if doc.knowledge_type != "external_http":
		return
	from huf.ai.knowledge.backends.external_http_backend import ExternalHTTPBackend

	try:
		ExternalHTTPBackend.validate_config(json.loads(doc.advanced_config or "{}"))
	except (ValueError, TypeError) as exc:
		frappe.throw(_("Invalid External HTTP configuration: {0}").format(exc))
	# Nothing is indexed locally, so a read-only source is queryable straight away.
	if doc.status in (None, "", "Pending"):
		doc.status = "Ready"


def mcp(doc):
	if doc.knowledge_type != "external_mcp":
		return
	from huf.ai.knowledge.backends.external_mcp_backend import ExternalMCPBackend

	try:
		ExternalMCPBackend.validate_config(json.loads(doc.advanced_config or "{}"))
	except (ValueError, TypeError) as exc:
		frappe.throw(_("Invalid External MCP configuration: {0}").format(exc))
	if doc.status in (None, "", "Pending"):
		doc.status = "Ready"
