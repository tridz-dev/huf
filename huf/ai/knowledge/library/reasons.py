"""Plain-language reasons for knowledge failures. Never returns raw exception text."""

import re

# (pattern, reason) checked in order against the lower-cased raw message.
_PATTERNS: list[tuple[str, str]] = [
	(r"401|unauthori[sz]ed|invalid api key|authentication", "Invalid API key or credentials."),
	(r"403|forbidden|permission", "Access was denied. Check the credentials and permissions."),
	(r"429|rate limit|too many requests|quota", "Rate limited by the provider. Try again in a few minutes."),
	(r"dimension|expects \d+", "The embedding model changed. Rebuild the search index."),
	(
		r"collection.*(missing|not found|deleted)|index.*(missing|not found)",
		"The search index is missing. Rebuild it.",
	),
	(r"timed out|timeout|worker died", "Processing was interrupted. Try again."),
	(
		r"connection (refused|reset)|unreachable|could not connect|resolve|name or service",
		"Could not connect to the search store.",
	),
	(r"needs a sign-in", "This address is private. Make it public, then try again."),
	(r"encrypted|password.protected", "This file is protected with a password."),
	(r"unsupported|not supported|unknown file", "This file type is not supported."),
	(r"empty|no text", "No readable text was found in this file."),
]
_GENERIC = "We could not read this file."
_GENERIC_SOURCE = "Search is unavailable. Open the source to see why."


def friendly_reason(raw: str | None, *, source: bool = False) -> str:
	"""Map a raw error message to a short sentence a person can act on."""
	text = (raw or "").lower()
	for pattern, reason in _PATTERNS:
		if re.search(pattern, text):
			return reason
	return _GENERIC_SOURCE if source else _GENERIC
