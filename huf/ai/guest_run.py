"""Let an anonymous visitor run an agent that opted in with ``allow_guest``.

The Agent Conversation, Agent Message, Agent Run and Agent Tool Call doctypes give no role access to
Guest, and they must keep giving none: a visitor must never read or list them over the REST API. A run
still has to write them. Once the run entrypoint has authorised the visitor against the agent
(``allow_guest``), it calls :func:`mark_guest_run`; the explicit permission checks on the run path then go
through :func:`may` and the inserts through :func:`allow_write`. The mark lives in ``frappe.flags``, so it
ends with the request or background job, and it is only ever honoured for the Guest user. Tools still run
as Guest, so tool permissions are unchanged.
"""

from __future__ import annotations

import frappe

_FLAG = "huf_guest_run"


def mark_guest_run(agent_name: str | None) -> bool:
	"""Mark this request or job as a guest run when the session is Guest and ``agent_name`` allows guests."""
	if frappe.session.user != "Guest" or not agent_name:
		return False
	if not frappe.db.get_value("Agent", agent_name, "allow_guest"):
		return False
	setattr(frappe.flags, _FLAG, True)
	return True


def active() -> bool:
	return frappe.session.user == "Guest" and bool(getattr(frappe.flags, _FLAG, False))


def may(doctype: str, ptype: str, doc=None) -> bool:
	"""``frappe.has_permission`` that also lets an authorised guest run write its own bookkeeping rows."""
	return active() or bool(frappe.has_permission(doctype, ptype, doc=doc))


def allow_write(doc):
	"""Skip the role check on a bookkeeping row written by an authorised guest run."""
	if active():
		doc.flags.ignore_permissions = True
	return doc
