"""Whitelisted API for flow publication history: list, read, diff, rollback, restore to draft."""

import frappe

from huf.ai.flow.versions import service


def _require_flow_access(flow_id: str, action: str) -> None:
	"""Flow permission guard; ``action`` is a guard_flow action or ``"huf"`` for Huf-only flows."""
	from huf.ai.flow.app_scope.api_guards import guard_flow, guard_huf_flow

	if action == "huf":
		guard_huf_flow(flow_id)
	else:
		guard_flow(flow_id, action)


@frappe.whitelist()
def list_flow_versions(flow_id: str, limit: int = 50, start: int = 0) -> list:
	_require_flow_access(flow_id, "view")
	return service.list_versions(flow_id, limit, start)


@frappe.whitelist()
def get_flow_version(flow_id: str, version_number: int) -> dict:
	_require_flow_access(flow_id, "view")
	return service.get_version(flow_id, version_number)


@frappe.whitelist()
def diff_flow_versions(flow_id: str, from_version, to_version="current") -> dict:
	_require_flow_access(flow_id, "view")
	return service.diff_versions(flow_id, from_version, to_version)


@frappe.whitelist(methods=["POST"])
def rollback_flow_version(flow_id: str, version_number: int, note: str | None = None) -> dict:
	_require_flow_access(flow_id, "huf")
	return service.rollback(flow_id, version_number, note)


@frappe.whitelist(methods=["POST"])
def restore_flow_version_to_draft(flow_id: str, version_number: int) -> dict:
	_require_flow_access(flow_id, "edit")
	return service.restore_to_draft(flow_id, version_number)
