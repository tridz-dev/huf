"""Who may run an agent with a model other than its own (ST-09.10)."""

from __future__ import annotations

import frappe

from huf.permissions import has_capability


def model_override_requested(agent_doc, provider=None, model=None) -> bool:
	"""True when ``provider``/``model`` ask for something other than the agent's configured model.

	Omitting a value, or passing the agent's own value, is not an override. In
	particular a caller that sends only ``model`` (no provider) with the agent's
	own model is not overriding anything.
	"""
	model_differs = bool(model) and model != agent_doc.model
	provider_differs = bool(provider) and provider != agent_doc.provider
	return model_differs or provider_differs


def is_model_override_allowed(agent_doc, provider=None, model=None, user=None) -> bool:
	"""Whether ``user`` may run ``agent_doc`` with this provider/model (ST-09.10).

	An empty allow-list means "only the agent's configured model is accepted":
	anything else needs the ``agent.model.override`` capability. A model that is
	on the agent's allow-list (matched on model, and on provider when one is
	given) is open to every user.
	"""
	if not model_override_requested(agent_doc, provider, model):
		return True

	effective_model = model or agent_doc.model
	rows = frappe.get_all(
		"Agent Allowed Model",
		filters={"parent": agent_doc.name},
		fields=["provider", "model"],
	)
	for row in rows:
		if row.model == effective_model and (not provider or row.provider == provider):
			return True

	return bool(has_capability(user or frappe.session.user, "agent.model.override"))


def stored_conversation_model(conv_doc, agent_name: str, is_allowed=is_model_override_allowed) -> str | None:
	"""The model a stored conversation should be sent with.

	``Agent Conversation.model`` is set on every run, so it also holds the agent's
	default (or an old default after the agent's model changed). Only a model the
	caller is actually allowed to override with is passed on as an override;
	anything else is an inherited value and the agent's current model applies.
	"""
	stored = getattr(conv_doc, "model", None)
	if not stored:
		return None
	agent_doc = frappe.get_cached_doc("Agent", agent_name)
	return stored if is_allowed(agent_doc, None, stored, user=frappe.session.user) else None


def stream_override_denied(agent_doc, provider, model, conversation_id) -> bool:
	"""SSE path (B-15): same rule as the REST endpoints for a non-Guest caller.

	A model equal to the agent's (or the one inherited by the caller's own conversation) is not an override.
	"""
	inherited = bool(
		model
		and conversation_id
		and frappe.db.get_value("Agent Conversation", conversation_id, ["model", "owner"], as_dict=True)
		== {"model": model, "owner": frappe.session.user}
	)
	return not inherited and not is_model_override_allowed(agent_doc, provider, model, user=frappe.session.user)
