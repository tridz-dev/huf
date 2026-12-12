"""Single source of truth for the text sent to a sender when an agent run fails.

Order: ``suppress_error_reply`` (send nothing) > ``Gateway.error_reply_text`` > the
``fallback_reply_text`` credential row > the translated default. Every gateway
(Telegram, WhatsApp, Slack, ...) resolves its notice here; adapters only transport it.
"""

from __future__ import annotations

from frappe import _

from huf.ai.gateway_core.event_helpers import _lang_code
from huf.ai.gateway_core.fallback_texts import _FALLBACK_TEXTS


def error_reply_suppressed(gateway) -> bool:
	"""True when the gateway explicitly opted out of failure notices."""
	try:
		return bool(int(getattr(gateway, "suppress_error_reply", 0) or 0))
	except (TypeError, ValueError):
		return False


def _configured_text(gateway) -> str:
	try:
		from huf.ai.gateway_service import _gateway_fallback_reply_text

		return str(_gateway_fallback_reply_text(gateway) or "").strip()
	except Exception:
		return str(getattr(gateway, "error_reply_text", "") or "").strip()


def default_failure_text(gateway, event) -> str:
	"""Translated apology in the contact's language, else the gateway language, else the site language."""
	try:
		from huf.ai.gateway_service import _contact_language

		contact = _contact_language(event)
	except Exception:
		contact = ""
	for code in (contact, _lang_code(getattr(gateway, "fallback_template_language", ""))):
		if code and code != "en" and code in _FALLBACK_TEXTS:
			return _FALLBACK_TEXTS[code]["error"]
	default = "Sorry, something went wrong. Please try again."
	try:
		translated = _("Sorry, something went wrong. Please try again.")
	except Exception:  # no site bound (unit tests, early boot)
		return default
	return translated if isinstance(translated, str) and translated else default


def resolve_failure_notice(gateway, event):
	"""Return ``(text, is_custom)``; ``text`` is None when the gateway opted out."""
	if error_reply_suppressed(gateway):
		return None, False
	custom = _configured_text(gateway)
	if custom:
		return custom, True
	return default_failure_text(gateway, event), False
