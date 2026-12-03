"""Plain-language reasons for knowledge failures. Never returns raw exception text."""

import re

from huf.ai.knowledge.library.external_errors import DB_REASONS, database_reason, looks_like_postgres

# (pattern, reason) checked in order against the lower-cased raw message.
NO_PROVIDER = "Choose an AI provider for this embedding model."
MODEL_NOT_FOUND = "That embedding model was not found for this provider."
DIMENSION_MISMATCH = "The embedding size does not match this source. Change the dimension in Settings and rebuild."
# Our own check states both sizes; keep them in the sentence.
_SIZES = re.compile(r"embedding size \((\d+)\) does not match this source \((\d+)\)")

_PATTERNS: list[tuple[str, str]] = [
	# A bare model name with no provider is sent to Vertex, which wants Google sign-in, not the key.
	(r"default credentials|application default", NO_PROVIDER),
	# Before the generic "not supported"/404 rules: providers word a missing model many ways.
	(
		r"notfounderror|model_not_found|no such model|models?/[\w.:-]+ (is )?not found|"
		r"model [^.]{0,80}(not found|does not exist|not available)|not found for api version",
		MODEL_NOT_FOUND,
	),
	(r"401|unauthori[sz]ed|invalid api key|api key not valid|api_key_invalid|authentication", "Invalid API key or credentials."),
	(r"403|forbidden|permission", "Access was denied. Check the credentials and permissions."),
	(r"429|rate limit|too many requests|quota|resource.?exhausted", "Rate limited by the provider. Try again in a few minutes."),
	(r"dimension|expects \d+|assertionerror|vector size", DIMENSION_MISMATCH),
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


SEARCH_AUTH = "The search store rejected the API key. Check the key in Settings."
SEARCH_NOT_FOUND = "The search index was not found. Rebuild the search index."
SEARCH_UNREACHABLE = "The search store is not reachable right now."
SEARCH_BUSY = "The search store is busy. Try again in a moment."
SEARCH_FAILED = "This source could not be searched right now. Try again in a moment."
SEARCH_REASONS = DB_REASONS | frozenset({SEARCH_AUTH, SEARCH_NOT_FOUND, SEARCH_UNREACHABLE, SEARCH_BUSY, SEARCH_FAILED, DIMENSION_MISMATCH})

# (pattern, reason) for a failed search, checked in order. Never echo the raw text.
_SEARCH_PATTERNS: list[tuple[str, str]] = [
	(
		r"\b(401|403)\b|unauthori[sz]ed|forbidden|permission denied|authentication|invalid[^.]{0,20}(api )?key|"
		r"api[ _]key[^.]{0,20}(not valid|invalid|revoked|expired)|api_key_invalid",
		SEARCH_AUTH,
	),
	(r"\b429\b|rate limit|too many requests|quota|resource.?exhausted", SEARCH_BUSY),
	(r"dimension|expects \d+|vector size|assertionerror", DIMENSION_MISMATCH),
	(
		r"connection (refused|reset|error)|unreachable|could not connect|failed to connect|timed out|timeout|"
		r"name or service|max retries|network|unavailable|grpc|ssl|reset by peer",
		SEARCH_UNREACHABLE,
	),
	(r"\b404\b|not found|does not exist|no such (index|collection|model)|index_not_found|notfounderror", SEARCH_NOT_FOUND),
]


def search_reason(exc: BaseException | str) -> str:
	"""Plain reason a search failed. The one mapper for search, the agent tool and the library card."""
	text = exc if isinstance(exc, str) else f"{type(exc).__name__} {exc}"
	low = text.lower()
	if _SIZES.search(low):  # our own size check states both sizes
		return friendly_reason(low)
	if looks_like_postgres(low) and (db := database_reason(text)):
		return db
	for pattern, reason in _SEARCH_PATTERNS:
		if re.search(pattern, low):
			return reason
	if isinstance(exc, (ConnectionError, TimeoutError, OSError)):  # noqa: UP038
		return SEARCH_UNREACHABLE
	return SEARCH_FAILED


def friendly_reason(raw: str | None, *, source: bool = False) -> str:
	"""Map a raw error message to a short sentence a person can act on."""
	if raw in SEARCH_REASONS:
		return raw
	text = (raw or "").lower()
	sizes = _SIZES.search(text)
	if sizes:
		return (
			f"The embedding size ({sizes.group(1)}) does not match this source ({sizes.group(2)}). "
			"Change the dimension in Settings and rebuild."
		)
	for pattern, reason in _PATTERNS:
		if re.search(pattern, text):
			return reason
	return _GENERIC_SOURCE if source else _GENERIC


def as_page(reason: str) -> str:
	"""Same reason worded for a web page: a URL item is never called a file."""
	return re.sub(r"\bfile\b", "page", reason)


def item_reason(raw: str | None, url: str | None = None, file_name: str | None = None) -> str:
	"""Reason for one failed document, worded 'page' when the item is a URL and 'file' otherwise."""
	reason = friendly_reason(raw)
	return as_page(reason) if url and not file_name else reason


def is_page_item(url: str | None, file_name: str | None) -> bool:
	"""A Knowledge Input that came from a web address, not a file."""
	return bool(url) and not file_name


def unreadable_summary(count: int, first_reason: str = "", pages: bool = False) -> str:
	"""'This document could not be read.' (one) or '3 documents could not be read.' plus the cause, unless the
	cause only repeats the generic sentence. ``pages`` words it for web pages."""
	noun = "page" if pages else "document"
	head = f"This {noun} could not be read." if count == 1 else f"{count} {noun}s could not be read."
	if pages and first_reason:
		first_reason = as_page(first_reason)
	if not first_reason or first_reason in (_GENERIC, _GENERIC_SOURCE, as_page(_GENERIC)):
		return head
	return f"{head} {first_reason}"
