"""Gateway reliability hooks: failure/rejection notices and the Slack ack reaction.

Handlers are registered at import time (listed in ``_registered.MODULES`` by the
coordinator). Nothing here may ever raise into, or alter, a run.
"""

from __future__ import annotations

import re
from types import SimpleNamespace

import frappe

from huf.ai.gateways import hooks

NOTICE_TTL_SEC = 24 * 3600
ACK_REACTION = "hourglass_flowing_sand"
_TS_RE = re.compile(r"^\d+\.\d+$")

FAILURE_TEXT = "Sorry, something went wrong while handling your message. Reference: {ref}"
ROOM_NOT_APPROVED_REASON = "Room or sender is not approved for this gateway"
ROOM_NOT_APPROVED_TEXT = (
	"I'm not enabled in this channel yet. Ask a Huf admin to approve this channel (and you) for this gateway."
)
UNROUTED_TEXT = "I'm not set up to handle this here. Reference: {ref}"


def _claim(kind: str, event_name: str) -> bool:
	"""Return True the first time (kind, event) is seen; marks it in the cache. Fails closed."""
	try:
		key = f"huf:gw_notice:{kind}:{event_name}"
		cache = frappe.cache()
		# expires=True: a miss is otherwise memoised in frappe.local.cache and hides the set_value below.
		if cache.get_value(key, expires=True):
			return False
		cache.set_value(key, 1, expires_in_sec=NOTICE_TTL_SEC)
		return True
	except Exception:
		return False


def _notice_thread(channel, thread_ts, message_ts=None):
	"""A top-level message's own ts is its "thread": an ephemeral posted there is hidden in a thread view.

	Direct messages (channel ids starting with D) and replies to a top-level message get the notice at
	top level instead; only a notice for a message inside a real thread stays in that thread.
	"""
	if str(channel or "").startswith("D"):
		return None
	if thread_ts and message_ts and str(thread_ts) == str(message_ts):
		return None
	return thread_ts or None


def _event_message_ts(event):
	ref = parse_slack_message_ref(getattr(event, "provider_event_id", None))
	return ref[1] if ref else None


def _send_private_slack(gateway, event, text: str) -> None:
	"""Slack notices go only to the sender: ephemeral in the same channel/thread, else a DM.

	If neither works nothing is sent: a notice (it may carry a one-time link) must never land
	in the channel or thread where others can read it.
	"""
	sender = str(getattr(event, "sender_id", "") or "")
	channel = getattr(event, "conversation_id", None)
	if not sender:
		return
	from huf.ai.gateways.slack.context import get_slack_api

	api = get_slack_api(gateway)
	if channel:
		try:
			api.post_ephemeral(
				channel, sender, text=text,
				thread_ts=_notice_thread(channel, getattr(event, "thread_id", None), _event_message_ts(event)),
			)
			return
		except Exception:
			pass
	try:
		dm = api.conversations_open([sender])
		if dm:
			api.post_message(dm, text=text)
	except Exception:
		pass


def _send_notice(gateway, event, text: str) -> bool:
	"""Send the notice; True only when it went out as a public reply in the conversation (not Slack's private notice)."""
	if str(getattr(gateway, "provider", "") or "").lower() == "slack":
		_send_private_slack(gateway, event, text)
		return False
	from huf.ai.gateway_webhook import send_gateway_reply

	target = SimpleNamespace(
		conversation_id=getattr(event, "conversation_id", None),
		thread_id=getattr(event, "thread_id", None),
	)
	if not target.conversation_id:
		return False
	delivery = send_gateway_reply(gateway, target, text)
	_record_public_reply(event, delivery)
	return True


def _record_public_reply(event, delivery) -> None:
	"""Remember the outbound message id so delivery statuses join back to the event. Never raises."""
	try:
		from huf.ai.gateway_service import _record_reply_sent

		_record_reply_sent(event, getattr(delivery, "provider_message_id", None))
	except Exception:
		pass


def _failure_text(gateway, event) -> str:
	"""Gateway.error_reply_text, then the ``fallback_reply_text`` credential row, then the generic notice."""
	custom = ""
	try:
		from huf.ai.gateway_service import _gateway_fallback_reply_text

		custom = str(_gateway_fallback_reply_text(gateway) or "").strip()
	except Exception:
		custom = str(getattr(gateway, "error_reply_text", "") or "").strip()
	ref = getattr(event, "name", "")
	if custom:
		return custom
	try:
		from huf.ai.gateway_core.fallback_texts import _FALLBACK_TEXTS
		from huf.ai.gateway_service import _default_fallback_text

		localized = _default_fallback_text(gateway, event, "error")
		if localized and localized != _FALLBACK_TEXTS["en"]["error"]:
			return f"{localized} ({ref})"
	except Exception:
		pass
	return FAILURE_TEXT.format(ref=ref)


def _sender_opted_out(gateway, event) -> bool:
	if str(getattr(gateway, "provider", "") or "").lower() == "slack":
		return False
	try:
		from huf.ai.gateway_service import is_opted_out

		sender = getattr(event, "sender_id", None)
		return bool(sender and is_opted_out(gateway, sender))
	except Exception:
		return False


def _notify(kind: str, gateway, event, text: str) -> bool:
	try:
		name = str(getattr(event, "name", "") or "")
		if not name or not _claim(kind, name):
			return False
		return bool(_send_notice(gateway, event, text))
	except Exception:
		return False


def on_run_failure(gateway, event, kind, error) -> bool:
	"""Tell the sender the run failed. Returns True when that notice was delivered as a reply, so the caller
	does not add the generic fallback reply on top of it (the sender would get two error messages)."""
	# ``error`` is deliberately ignored: no internal error text reaches the user.
	if _sender_opted_out(gateway, event):
		return False
	return _notify("failure", gateway, event, _failure_text(gateway, event))


def on_event_rejected(gateway, event, status, reason) -> None:
	reason = str(reason or "")
	if reason.startswith(hooks.USER_VISIBLE_PREFIX):
		text = reason[len(hooks.USER_VISIBLE_PREFIX):].strip()
		if text:
			_notify("rejected", gateway, event, text)
	elif (
		status == "Rejected"
		and reason == ROOM_NOT_APPROVED_REASON
		and str(getattr(gateway, "provider", "") or "").lower() == "slack"
		and str(getattr(event, "conversation_id", "") or "")[:1] in ("C", "G")
	):
		# Once per channel per day, privately to the sender, so a first @mention is not met with silence.
		_notify("room_unapproved", gateway, SimpleNamespace(name=str(event.conversation_id), sender_id=event.sender_id,
			conversation_id=event.conversation_id, thread_id=getattr(event, "thread_id", None),
			provider_event_id=getattr(event, "provider_event_id", None)), ROOM_NOT_APPROVED_TEXT)
	elif status == "Unrouted":
		_notify("rejected", gateway, event, UNROUTED_TEXT.format(ref=getattr(event, "name", "")))


# ---- Slack ack reaction -------------------------------------------------
def parse_slack_message_ref(provider_event_id) -> tuple[str, str] | None:
	channel, sep, ts = str(provider_event_id or "").partition(":")
	if not sep or not channel or not _TS_RE.match(ts):
		return None
	return channel, ts


def _react(gateway, event, add: bool) -> None:
	try:
		ref = parse_slack_message_ref(getattr(event, "provider_event_id", None))
		if not ref:
			return
		from huf.ai.gateways.slack.context import get_slack_api

		api = get_slack_api(gateway)
		(api.add_reaction if add else api.remove_reaction)(ref[0], ref[1], ACK_REACTION)
	except Exception:
		pass


def slack_on_run_start(gateway, event, kind) -> None:
	_react(gateway, event, True)


def slack_on_run_end(gateway, event, kind, *_rest) -> None:
	_react(gateway, event, False)


hooks.register(hooks.ON_RUN_FAILURE, on_run_failure, priority=200)
hooks.register(hooks.ON_EVENT_REJECTED, on_event_rejected, priority=200)
hooks.register(hooks.ON_RUN_START, slack_on_run_start, provider="slack")
hooks.register(hooks.ON_RUN_SUCCESS, slack_on_run_end, provider="slack")
hooks.register(hooks.ON_RUN_FAILURE, slack_on_run_end, provider="slack", priority=50)
