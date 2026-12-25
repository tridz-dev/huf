"""Which deferred tools a run may already see."""

import frappe

from huf.ai.conversation_data_tools import _load_state

DISCOVERY_TOOL_NAMES = frozenset({"list_tool_groups", "search_tools", "describe_tool_group", "load_tools"})


def run_allowlist() -> set | None:
	"""The run's explicit tool allow-list, or None when the run is not restricted."""
	allowed = getattr(frappe.local, "huf_run_tool_allowlist", None)
	return set(allowed) if isinstance(allowed, (list, tuple, set, frozenset)) else None


def discovered_tool_names(kwargs: dict | None) -> set:
	"""Tool names unlocked for this run.

	Combines names loaded earlier in the conversation, names being loaded right now
	(``lazy_loaded_names``) and the run's allow-list: such a run is already restricted to a few
	named tools and may not include the discovery tools needed to unlock them.

	An unreadable conversation counts as "nothing discovered", so the run still works.
	"""
	kwargs = kwargs or {}
	names = set(kwargs.get("lazy_loaded_names") or ()) | (run_allowlist() or set())
	conversation_id = kwargs.get("conversation_id")
	if not conversation_id:
		return names
	try:
		data_json = frappe.db.get_value("Agent Conversation", conversation_id, "conversation_data")
		for item in _load_state(data_json)["items"]:
			if item.get("name") == "_lazy_tools":
				names.update((item.get("value") or {}).get("discovered") or [])
				break
	except Exception as e:
		frappe.logger("huf").debug(f"Could not resolve lazy-discovered tools for {conversation_id}: {e!s}")
	return names
