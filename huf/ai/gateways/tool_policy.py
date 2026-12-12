"""Generic confirm-before-write gate and per-gateway tool policy (WP A8).

Called from the tool wrapper in ``huf.ai.sdk_tools`` before a tool runs. Everything here is a
no-op for runs that did not originate from a gateway, so non-gateway behaviour is unchanged.

Three independent checks, applied in order for a gateway-originated run:

1. Tool policy (optional ``Gateway Tool Policy`` records). A channel-scoped policy overrides the
   gateway-wide one for that conversation. Allow list: only the listed tools run. Deny list:
   the listed tools are refused. No policy means no restriction.
2. Exfiltration guard. Once a Slack READ tool has run in this agent run, the Slack SEND tools
   are refused when they target a different channel than the one the run came from, unless an
   applicable policy sets ``allow_cross_channel_send``. The flag is tracked per agent run in
   the cache (it is cheap, per-run state; fail-closed when the origin channel is unknown).
3. Confirmation. A tool flagged ``requires_confirmation`` is never executed by the gate, in ANY
   run (gateway, web, mobile). It is parked by ``huf.ai.tool_confirmation`` (Agent Tool
   Confirmation) until the requesting user approves; a registered ``set_confirmer`` overrides
   that for gateway runs. Any failure to park refuses the call (fail closed).
"""

from __future__ import annotations

import json
import re

import frappe

POLICY_DOCTYPE = "Gateway Tool Policy"
ALLOW = "Allow list"
DENY = "Deny list"

SLACK_READ_TOOLS = frozenset({"slack_get_channel_history", "slack_search_messages"})
# Outbound tools that can carry data out of the run. ``gateway_send`` (any recipient) and
# ``gateway_handoff`` (pings chosen assignees) are cross-target by nature; ``gateway_reply``
# always answers the originating conversation (see ORIGIN_ONLY_SEND_TOOLS).
SLACK_SEND_TOOLS = frozenset(
	{
		"slack_send_message",
		"slack_send_thread_reply",
		"gateway_send",
		"gateway_reply",
		"gateway_handoff",
	}
)
ORIGIN_ONLY_SEND_TOOLS = frozenset({"gateway_reply"})

_CTX_PREFIX = "huf_a8_ctx:"
_READ_PREFIX = "huf_a8_slack_read:"
_TTL = 6 * 3600
# A "not a gateway run" answer may be wrong right after the run starts (row not visible yet),
# so it is only cached briefly.
_NEGATIVE_TTL = 60

_CONFIRMER = None


def set_confirmer(fn) -> None:
	"""Register ``fn(context, tool_name, args) -> dict | None``.

	A returned dict is handed to the model as the tool result (the call is NOT executed by the
	gate); ``None`` means the confirmer could not take the request and the call is refused."""
	global _CONFIRMER
	_CONFIRMER = fn


def _cache():
	cache = frappe.cache
	return cache() if callable(cache) and not hasattr(cache, "get_value") else cache


def _name_variants(name: str) -> set[str]:
	name = str(name or "").strip()
	return {name, re.sub(r"[^a-zA-Z0-9_-]", "_", name)} - {""}


def parse_tools(text) -> set[str]:
	if isinstance(text, (list, tuple, set)):
		items = [str(t) for t in text]
	else:
		items = re.split(r"[\n,]", str(text or ""))
	return {t.strip() for t in items if t and t.strip()}


def _get(obj, key, default=None):
	if isinstance(obj, dict):
		return obj.get(key, default)
	return getattr(obj, key, default)


# ------------------------------------------------------------------ run context
def resolve_gateway_context(agent_run_id) -> dict | None:
	"""Map an agent run to its originating Gateway Event: ``{gateway, channel, event}`` or None.

	Gateway runs carry ``idempotency_key == "gw:<Gateway Event name>"``; Gateway Event.agent_run
	is only filled after the run, so it cannot be used while tools execute."""
	if not agent_run_id:
		return None
	key = f"{_CTX_PREFIX}{agent_run_id}"
	cache = _cache()
	cached = cache.get_value(key)
	if cached is not None and cached != "":
		return None if cached == "-" else (json.loads(cached) if isinstance(cached, (str, bytes)) else cached)
	ctx = None
	idem = frappe.db.get_value("Agent Run", agent_run_id, "idempotency_key")
	if isinstance(idem, str) and idem.startswith("gw:"):
		row = frappe.db.get_value(
			"Gateway Event", idem[3:], ["name", "gateway", "conversation_id"], as_dict=True
		)
		if row:
			ctx = {"gateway": _get(row, "gateway"), "channel": _get(row, "conversation_id"), "event": _get(row, "name")}
	cache.set_value(key, json.dumps(ctx) if ctx else "-", expires_in_sec=_TTL if ctx else _NEGATIVE_TTL)
	return ctx


# ------------------------------------------------------------------ policy
def get_policy(gateway, channel=None) -> dict | None:
	"""Applicable policy: channel-scoped if one exists for ``channel``, else gateway-wide, else None."""
	gateway = getattr(gateway, "name", gateway)
	rows = frappe.get_all(
		POLICY_DOCTYPE,
		filters={"gateway": gateway},
		fields=["scope", "mode", "tools", "allow_cross_channel_send"],
	) or []
	chosen = None
	for row in rows:
		scope = (_get(row, "scope") or "").strip()
		if scope and channel and scope == str(channel):
			chosen = row
			break
		if not scope and chosen is None:
			chosen = row
	if chosen is None:
		return None
	return {
		"mode": _get(chosen, "mode") or ALLOW,
		"tools": parse_tools(_get(chosen, "tools")),
		"allow_cross_channel_send": bool(_get(chosen, "allow_cross_channel_send")),
	}


def get_allowed_tools(gateway, event=None):
	"""Explicit allow-list for this gateway/event, or None when no allow-list restricts tools
	(no policy, or a deny-list policy: use :func:`is_tool_allowed` for the full answer)."""
	policy = get_policy(gateway, _get(event, "conversation_id") if event is not None else None)
	if policy and policy["mode"] == ALLOW:
		return set(policy["tools"])
	return None


def is_tool_allowed(gateway, event, tool_name) -> bool:
	policy = get_policy(gateway, _get(event, "conversation_id") if event is not None else None)
	if not policy:
		return True
	listed_names = set().union(*(_name_variants(t) for t in policy["tools"])) if policy["tools"] else set()
	listed = bool(_name_variants(tool_name) & listed_names)
	return listed if policy["mode"] == ALLOW else not listed


# ------------------------------------------------------------------ gate
def _denied(message: str, **extra) -> str:
	return json.dumps({"error": message, "denied": True, **extra})


def _channel_arg(args: dict) -> str:
	return str((args or {}).get("channel") or "").strip()


def _park(ctx, tool_name, args, agent_run_id, conversation_id, agent_name=None, tool_call_id=None) -> str:
	"""Park a requires_confirmation call (every run type). Fails closed."""
	from huf.ai import tool_confirmation
	from huf.ai.tool_confirmation import flow_publish  # noqa: F401 (the except clause below needs the module loaded)

	try:
		if _CONFIRMER is not None and ctx:
			out = _CONFIRMER(ctx, tool_name, dict(args or {}))
			if out is not None:
				return json.dumps(out, default=str)
		from huf.ai import tool_confirmation

		return json.dumps(
			tool_confirmation.park(tool_name, dict(args or {}), agent_run_id, conversation_id, agent_name, tool_call_id),
			default=str,
		)
	except tool_confirmation.flow_publish.PublishRequestRejected as exc:
		return _denied(str(exc), code="publish_request_rejected", requires_confirmation=True)
	except tool_confirmation.SummaryUnresolved:
		return _denied(
			f"Tool '{tool_name}' sends messages but its recipient count could not be resolved, so it was not "
			"executed and no confirmation was created.",
			error="confirmation_summary_unresolved",
			requires_confirmation=True,
		)
	except Exception:
		frappe.log_error(title="tool confirmation park failed")
		return _denied(
			f"Tool '{tool_name}' requires confirmation and could not be parked. It was not executed.",
			requires_confirmation=True,
		)


def _tool_is_outbound(tool_name) -> bool:
	"""True when the Agent Tool Function row is flagged ``is_outbound`` (such tools always need confirmation)."""
	try:
		return frappe.db.get_value("Agent Tool Function", {"tool_name": tool_name}, "is_outbound") in (1, True, "1")
	except Exception:
		return False


def _explicit_requires_confirmation(tool_name) -> bool:
	try:
		return frappe.db.get_value("Agent Tool Function", {"tool_name": tool_name}, "requires_confirmation") in (1, True, "1")
	except Exception:
		return True  # cannot read the flag: fail closed


def _needs_confirmation(tool_name, args, requires_confirmation, is_outbound) -> bool:
	"""Outbound flag is per-action for multi-action tools (see tools.messaging.outbound_actions): only sending actions
	pause; read actions run. An explicit ``requires_confirmation`` on the tool row still gates every action."""
	from huf.ai.tools.messaging.outbound_actions import is_outbound_call

	outbound = is_outbound_call(tool_name, args)
	if outbound is None:
		return bool(requires_confirmation or is_outbound or _tool_is_outbound(tool_name))
	if outbound:
		return True
	# read-only action on a mapped tool: the passed flag merges requires_confirmation and is_outbound, so
	# re-read the explicit requires_confirmation from the tool row
	return _explicit_requires_confirmation(tool_name)


def check_tool_call(
	tool_name,
	args,
	agent_run_id,
	requires_confirmation=False,
	conversation_id=None,
	agent_name=None,
	is_outbound=False,
	tool_call_id=None,
) -> str | None:
	"""Return a JSON tool result string if the call must NOT run, else None (proceed).

	Effective confirmation = ``requires_confirmation`` OR ``is_outbound`` (PLAN 06: any outbound tool pauses)."""
	requires_confirmation = _needs_confirmation(tool_name, args, requires_confirmation, is_outbound)
	if requires_confirmation:
		from huf.ai import draft_approvals

		if draft_approvals.consume(tool_name, args, agent_run_id):
			requires_confirmation = False  # Try-panel approve-once grant for this draft run
	try:
		ctx = resolve_gateway_context(agent_run_id)
	except Exception:
		# A run id exists but the lookup failed: we cannot rule out a gateway run, fail closed.
		if agent_run_id:
			return _denied("Tool call blocked: the gateway tool policy could not be evaluated.")
		ctx = None
	if not ctx:
		# Not a gateway run (web / mobile / desktop): only the confirmation gate applies.
		if requires_confirmation:
			return _park(None, tool_name, args, agent_run_id, conversation_id, agent_name, tool_call_id)
		return None
	try:
		gateway, channel = ctx["gateway"], ctx.get("channel")
		event = {"conversation_id": channel}
		if not is_tool_allowed(gateway, event, tool_name):
			return _denied(f"Tool '{tool_name}' is not allowed by this gateway's tool policy.")
		names = _name_variants(tool_name)
		if (
			names & SLACK_SEND_TOOLS
			and not names & ORIGIN_ONLY_SEND_TOOLS
			and _cache().get_value(f"{_READ_PREFIX}{agent_run_id}")
		):
			target = _channel_arg(args)
			if not target or target != str(channel or ""):
				policy = get_policy(gateway, channel)
				if not (policy and policy["allow_cross_channel_send"]):
					return _denied(
						"Sending to a different Slack channel after reading Slack messages in the "
						"same run is not allowed.",
						reason="exfiltration_guard",
					)
		if requires_confirmation:
			# never pass the channel as a conversation id: it would address a bogus realtime event
			return _park(ctx, tool_name, args, agent_run_id, conversation_id, agent_name, tool_call_id)
	except Exception:
		# Gateway run, but the gate itself failed: fail closed.
		return _denied("Tool call blocked: the gateway tool policy could not be evaluated.")
	return None


def note_tool_executed(tool_name, agent_run_id) -> None:
	"""Record that a Slack read tool ran in this run (arms the exfiltration guard)."""
	if not agent_run_id or not (_name_variants(tool_name) & SLACK_READ_TOOLS):
		return
	try:
		if resolve_gateway_context(agent_run_id):
			_cache().set_value(f"{_READ_PREFIX}{agent_run_id}", 1, expires_in_sec=_TTL)
	except Exception:
		pass
