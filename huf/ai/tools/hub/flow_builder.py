"""Hub flow-builder tools, read-only part (T06-PR1): discover flows, node types, step tools and data.

Every handler goes through ``_require_flow_builder``: the site kill-switch
``huf_hub_flow_builder_enabled`` (default on) and the builder roles. The gate
applies to reads as well, because the Hub is a privileged caller. Per-flow and
per-DocType permission checks happen again inside ``huf.ai.flow.builder.discovery``.
"""

import frappe
from frappe import _

from huf.ai.flow.builder import discovery
from huf.ai.tools.builder import BUILDER_ROLES

KILL_SWITCH_KEY = "huf_hub_flow_builder_enabled"
_OFF_VALUES = (0, "0", False, "false", "False", "no", "off")


def flow_builder_enabled() -> bool:
	"""True unless the site config turns the flow builder off (missing key means on)."""
	value = frappe.conf.get(KILL_SWITCH_KEY, 1)
	return value not in _OFF_VALUES


def _require_flow_builder():
	"""Throw unless the flow builder is switched on and the session user holds a builder role."""
	if not flow_builder_enabled():
		frappe.throw(_("The flow builder is turned off on this site."), frappe.PermissionError)
	if not set(frappe.get_roles()) & set(BUILDER_ROLES):
		frappe.throw(
			_("Only System Managers or Huf Managers can use the flow builder."),
			frappe.PermissionError,
		)


def list_flows(status=None, query=None, limit=None, **_kwargs):
	_require_flow_builder()
	return discovery.list_flows(status=status, query=query, limit=limit or discovery.MAX_ROWS)


def get_flow(flow_id=None, **_kwargs):
	_require_flow_builder()
	return discovery.get_flow(flow_id)


def list_flow_node_types(category=None, **_kwargs):
	_require_flow_builder()
	return discovery.list_node_types(category=category)


def describe_flow_node_type(type=None, **_kwargs):
	_require_flow_builder()
	return discovery.describe_node_type(type)


def list_flow_step_tools(query=None, limit=None, **_kwargs):
	_require_flow_builder()
	return discovery.list_step_tools(query=query, limit=limit or discovery.MAX_ROWS)


def describe_doctype_for_flow(doctype=None, **_kwargs):
	_require_flow_builder()
	return discovery.describe_doctype_for_flow(doctype)


def get_flow_data_catalog(flow_id=None, node_id=None, **_kwargs):
	_require_flow_builder()
	return discovery.get_flow_data_catalog(flow_id, node_id)
