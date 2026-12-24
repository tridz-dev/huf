"""Desktop pin: persist and restore the desktop context pinned on a run.

Moved out of ``huf.ai.agent.integration`` unchanged; that module re-exports these names. Its globals (``frappe`` ...)
are reached through a function-level ``from huf.ai.agent import integration`` so patches on it still apply.
"""


def _desktop_runtime_context(desktop_ctx, conversation_id=None, run=None, sign=True):
	"""Persistable pin for ``runtime_context['desktop']`` (identifiers only, no secrets).

	``origin``, ``device_id`` and ``agent_policy`` are covered by ``sig``: ``runtime_context`` is
	writable by a Huf User, so the worker honours them only from a verified pin. With ``run`` the
	signature also binds the pin to that Agent Run (name, conversation, agent, creation, prompt), so
	it cannot be replayed in another run. ``sign=False`` returns the pin without a signature (the
	run does not exist yet; :func:`_sign_run_desktop_pin` signs it right after the insert).
	"""
	if not desktop_ctx:
		return None
	from huf.ai.desktop.executor import sign_pin

	pin = {
		"executor_id": desktop_ctx.get("executor_id"),
		"fingerprint": desktop_ctx.get("fingerprint"),
		"user": desktop_ctx.get("user"),
		"label": desktop_ctx.get("label"),
	}
	# The local-capability catalog the lease published at send time: tools are built from
	# this snapshot for the whole run (a later change only affects new runs).
	if desktop_ctx.get("catalog_hash"):
		pin["catalog_hash"] = desktop_ctx["catalog_hash"]
	if desktop_ctx.get("origin"):
		pin["origin"] = desktop_ctx["origin"]
	if desktop_ctx.get("device_id"):
		pin["device_id"] = desktop_ctx["device_id"]
	if desktop_ctx.get("agent_policy"):
		pin["agent_policy"] = desktop_ctx["agent_policy"]
	if desktop_ctx.get("origin") == "remote" and desktop_ctx.get("origin_ip"):
		pin["origin_ip"] = desktop_ctx["origin_ip"]
	if sign:
		pin["sig"] = sign_pin(pin, conversation_id, run)
	return pin


def _sign_run_desktop_pin(run_doc, runtime_context, conversation_id):
	"""Sign the desktop pin of a just-inserted run, bound to that run, and store it.

	The run name and creation time exist only after the insert, so the pin is written unsigned and
	signed in the same transaction (nothing can drain the run before it commits). An unsigned pin
	is treated as remote, so a failure here fails closed."""
	from huf.ai.agent import integration

	from huf.ai.agent.key_restriction import keep
	from huf.ai.desktop.executor import sign_pin

	pin = dict((runtime_context or {}).get("desktop") or {})
	if not pin:
		return
	pin.pop("sig", None)
	pin["sig"] = sign_pin(pin, conversation_id, run_doc)
	runtime_context["desktop"] = pin
	keep(run_doc, runtime_context)
	integration.frappe.db.set_value(
		"Agent Run",
		run_doc.name,
		"runtime_context",
		integration.frappe.as_json(runtime_context),
		update_modified=False,
	)


def _desktop_ctx_from_runtime_context(
	context, run_owner=None, conversation_owner=None, conversation_id=None, run=None
):
	"""Re-resolve a pinned desktop ctx in the worker.

	The identity comes from the run OWNER, never from the session user (a queued run
	drained by the stale-run sweeper has session user Administrator). The pin is
	honoured only if ALL hold, otherwise the run proceeds without desktop tools:

	* ``pinned.user`` equals the run owner (Frappe sets ``owner``; a user cannot
	  forge it, unlike ``runtime_context`` which a Huf User can write on insert);
	* the conversation, when known, is owned by the same user;
	* the lease is still live and owned by that user.

	The returned ctx keeps the ORIGINAL pinned fingerprint, so a workspace switch
	after the send is still detected.
	"""
	from huf.ai.agent import integration

	pinned = (context or {}).get("desktop")
	if not pinned or not isinstance(pinned, dict):
		return None
	if not run_owner or pinned.get("user") != run_owner:
		integration.frappe.logger("huf").warning("Dropping desktop pin: pinned user is not the run owner")
		return None
	if conversation_owner and conversation_owner != run_owner:
		integration.frappe.logger("huf").warning("Dropping desktop pin: conversation belongs to another user")
		return None
	try:
		from huf.ai.desktop.executor import resolve_desktop_ctx

		live = resolve_desktop_ctx(pinned.get("executor_id"), user=run_owner)
	except Exception as exc:
		integration.frappe.logger("huf").warning(f"desktop ctx re-resolution failed: {exc!s}")
		return None
	if not live or live.get("user") != run_owner:
		return None
	resolved = {**live, "fingerprint": pinned.get("fingerprint") or live.get("fingerprint")}
	# The catalog is the PINNED one, never the lease's current one.
	resolved.pop("catalog_hash", None)
	if pinned.get("catalog_hash"):
		resolved["catalog_hash"] = pinned["catalog_hash"]
	# Origin and the agent policy are honoured only from a pin the server signed. An unsigned or
	# altered pin (a forged Agent Run) is treated as REMOTE with no policy, which the dispatcher
	# refuses unless remote control is on for the desktop and the agent.
	try:
		from huf.ai.desktop.executor import pin_is_fresh, verify_pin

		# The signature must be FOR THIS RUN (name, conversation, agent, creation, prompt): a pin
		# copied out of another run, or kept while the run is rewritten and re-queued, fails it. With
		# no run to bind to, nothing verifies.
		signed = run is not None and verify_pin(pinned, conversation_id, run) and pin_is_fresh(run)
	except Exception:
		signed = False
	if signed:
		resolved["origin"] = (
			pinned.get("origin") if pinned.get("origin") in ("desktop", "remote") else "remote"
		)
		if pinned.get("agent_policy"):
			resolved["agent_policy"] = pinned["agent_policy"]
		if pinned.get("origin_ip"):
			resolved["origin_ip"] = pinned["origin_ip"]
		if pinned.get("device_id") and live.get("device_id") != pinned["device_id"]:
			integration.frappe.logger("huf").warning(
				"Dropping desktop pin: the executor now belongs to another device"
			)
			return None
		if resolved["origin"] == "desktop":
			# Desktop origin is single-use: only the execution that claims the pin gets it. A run
			# that is executed again (re-queued by a client, or drained again after a lost lease) is
			# a fresh server decision, REMOTE, against the agent's current policy.
			from huf.ai.desktop.executor import claim_desktop_pin, replay_policy

			if not claim_desktop_pin(run.get("name") if isinstance(run, dict) else run.name):
				integration.frappe.logger("huf").warning(
					"Desktop pin already used: run is executed again as remote"
				)
				resolved["origin"] = "remote"
				resolved["agent_policy"] = replay_policy(
					run.get("agent") if isinstance(run, dict) else run.agent
				)
				if not resolved["agent_policy"]:
					resolved.pop("agent_policy")
				resolved.pop("origin_ip", None)
	else:
		resolved["origin"] = "remote"
		resolved.pop("agent_policy", None)
	return resolved
