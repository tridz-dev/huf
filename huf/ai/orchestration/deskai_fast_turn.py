"""DeskAI fast-turn hook for AgentManager (kept out of integration.py for size)."""

import frappe


def try_fast_agent(manager, instructions, memory_query, conversation_id):
    """Return the DeskAI fast agent, or None to fall back to the normal agent."""
    try:
        from huf.ai.deskai.tools.speed import build_agent

        return build_agent(manager, instructions, memory_query, conversation_id)
    except Exception as e:
        frappe.log_error(title="DeskAI Fast Turn Error", message=f"Falling back to the normal agent: {e}")
        return None
