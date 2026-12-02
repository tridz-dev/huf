"""Hub flow-builder tools: discovery (T06-PR1, read-only) and Draft create / patch / fork (T06-PR2).

Every handler goes through ``_require_flow_builder``: the site kill-switch
``huf_hub_flow_builder_enabled`` (default on) and the builder roles. The gate
applies to reads as well, because the Hub is a privileged caller. Per-flow and
per-DocType permission checks happen again inside ``huf.ai.flow.builder.discovery``.
"""

import frappe
from frappe import _

from huf.ai.flow.builder import discovery, service
from huf.ai.tools.builder import BUILDER_ROLES, _as_bool, _parse_list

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


def create_flow_draft(name=None, description=None, category=None, ops=None, confirm=None, **_kwargs):
	"""New Draft flow with one unset trigger; optional ``ops`` shape it in the same call (confirm=false previews)."""
	_require_flow_builder()
	parsed = _parse_list(ops, "ops") if ops else None
	return service.create_flow_draft(
		name or "", description or "", category or "", parsed, confirm=_as_bool(True if confirm is None else confirm)
	)


def update_flow_draft(flow_id=None, ops=None, confirm=None, **_kwargs):
	"""Apply patch operations to a Draft flow. confirm=false (default) previews and writes nothing."""
	_require_flow_builder()
	return service.update_flow_draft(flow_id, _parse_list(ops, "ops"), confirm=_as_bool(confirm))


def fork_flow_to_draft(flow_id=None, **_kwargs):
	"""Copy a flow (Active and Archived included) into a new Draft."""
	_require_flow_builder()
	return service.fork_flow_to_draft(flow_id)
