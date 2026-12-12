"""Plain-language reasons for knowledge failures. Never returns raw exception text."""

import re

from huf.ai.knowledge.library.external_errors import DB_REASONS, database_reason, looks_like_postgres

# (pattern, reason) checked in order against the lower-cased raw message.
NO_PROVIDER = "Choose an AI provider for this embedding model."
NO_API_KEY = "The embedding provider has no API key. Add one under AI Providers, then try again."
MODEL_NOT_FOUND = "That embedding model was not found for this provider."
DIMENSION_MISMATCH = "The embedding size does not match this source. Change the dimension in Settings and rebuild."
# Our own check states both sizes; keep them in the sentence.
_SIZES = re.compile(r"embedding size \((\d+)\) does not match this source \((\d+)\)")

# pgvector: "expected 768 dimensions, not 3072" (table size first, embedding size second).
_PG_DIMS = re.compile(r"expected (\d+) dimensions?, not (\d+)")


def _dimension_reason(text: str) -> str | None:
	if m := _SIZES.search(text):
		table, embedding = m.group(2), m.group(1)
	elif m := _PG_DIMS.search(text):
		table, embedding = m.group(1), m.group(2)
	else:
		return None
	return (
		f"The embedding size ({embedding}) does not match this source ({table}). "
		"Change the dimension in Settings and rebuild."
	)


OCR_MODEL_UNUSABLE = (
	"The OCR model could not read this file. Pick a model that supports OCR or vision under AI Models, "
	"or set the stage to skip on error."
)
OCR_MODEL_MISSING = "The OCR model was not found under AI Models. Choose an existing model for the OCR stage."
OCR_PROVIDER_MISSING = "The AI Provider for the OCR model does not exist. Fix the provider on the AI Model."
OCR_NO_API_KEY = "The OCR provider has no valid API key. Check it under AI Providers."
OCR_IMAGE_SIZE = "The file or its pages are too large for the OCR model. Use a smaller file or fewer pages."
OCR_UNREACHABLE = "Could not reach the OCR provider. Try again in a few minutes."
_OCR_SIZE_WORDS = re.compile(r"too (large|big)|dimensions?\b[^.]{0,40}(large|big|limit|max)|maximum")
_OCR_BYTES_LIMIT = re.compile(
	r"\b(image|file|page|payload|document)s?\b[^.]{0,30}too (large|big)|"
	r"\bexceeds?\b[^.]{0,30}\d+(\.\d+)?\s*(kb|mb|gb)\b"
)
_FILE_TYPE_UNSUPPORTED = "This file type is not supported."
_STORE_UNREACHABLE = "Could not connect to the search store."
OCR_PAGE_CAP = "The OCR page or cost limit leaves no pages to read. Raise the limit on the OCR stage."
BACKEND_COUCHBASE_SIMILARITY = (
	"Couchbase rejected the Similarity setting. Cosine needs Couchbase Server 8.0 or newer; "
	"choose dot_product or l2_norm in Settings."
)
BACKEND_SETUP_FAILED = (
	"The search store rejected the request while setting up the index. "
	"Check the backend settings and the search store logs."
)
BACKEND_REASONS = frozenset({BACKEND_COUCHBASE_SIMILARITY, BACKEND_SETUP_FAILED})
# The Couchbase backend wraps its failures with this prefix; the text after it
# can carry hosts and server detail, so it is mapped, never echoed.
_BACKEND_FAILURE = re.compile(r"\bcouchbase connection failed\b")
_COUCHBASE_SIMILARITY = re.compile(r"invalid similarity metric")
_FILE_ONLY_REASONS = frozenset({_FILE_TYPE_UNSUPPORTED, "No readable text was found in this file.", "This file is protected with a password."})
_OCR_STAGE = re.compile(r"ocr failed|stage extract_(ocr|vision)")

_PATTERNS: list[tuple[str, str]] = [
	# First: a missing key must not fall through to a later rule that matches words in the wrapper text.
	(r"missing (credentials|[\w .-]{0,40}api[ _-]?key)|no [\w .-]{0,40}api[ _-]?key|api[ _-]?key [^.]{0,20}(missing|required|not set|not configured)", NO_API_KEY),
	# A bare model name with no provider is sent to Vertex, which wants Google sign-in, not the key.
	(r"default credentials|application default", NO_PROVIDER),
	# Before the generic "not supported"/404 rules: providers word a missing model many ways.
	(
		r"(?<![a-z])notfounderror|model_not_found|no such model|models?/[\w.:-]+ (is )?not found|"
		r"model [^.]{0,80}(not found|does not exist|not available)|not found for api version",
		MODEL_NOT_FOUND,
	),
	(r"401|unauthori[sz]ed|invalid api key|api key not valid|api_key_invalid|authentication", "Invalid API key or credentials."),
	(r"403|forbidden|permission", "Access was denied. Check the credentials and permissions."),
	(r"429|rate ?limit|too many requests|quota|resource.?exhausted", "Rate limited by the provider. Try again in a few minutes."),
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
	(r"\b404\b|not found|does not exist|no such (index|collection|model)|index_not_found|(?<![a-z])notfounderror", SEARCH_NOT_FOUND),
]


def search_reason(exc: BaseException | str) -> str:
	"""Plain reason a search failed. The one mapper for search, the agent tool and the library card."""
	text = exc if isinstance(exc, str) else f"{type(exc).__name__} {exc}"
	low = text.lower()
	if _dimension_reason(low):  # a size check states both sizes
		return friendly_reason(low)
	if looks_like_postgres(low) and (db := database_reason(text)):
		return db
	for pattern, reason in _SEARCH_PATTERNS:
		if re.search(pattern, low):
			return reason
	if isinstance(exc, (ConnectionError, TimeoutError, OSError)):  # noqa: UP038
		return SEARCH_UNREACHABLE
	return SEARCH_FAILED


def _ocr_reason(text: str) -> str:
	"""Reason for a failed OCR/vision stage: shared rules, but model/key wording is about OCR, not embeddings."""
	if re.search(r"was not found under ai models|no ai model configured", text):
		return OCR_MODEL_MISSING
	if re.search(r"points to the ai provider[^.]{0,120}does not exist", text):
		return OCR_PROVIDER_MISSING
	if re.search(r"page/cost cap", text):
		return OCR_PAGE_CAP
	if _OCR_BYTES_LIMIT.search(text):
		return OCR_IMAGE_SIZE
	for pattern, reason in _PATTERNS:
		if re.search(pattern, text):
			if reason == MODEL_NOT_FOUND:
				return OCR_MODEL_UNUSABLE
			if reason in (NO_API_KEY, NO_PROVIDER):
				return OCR_NO_API_KEY
			if reason == _FILE_TYPE_UNSUPPORTED:
				return OCR_MODEL_UNUSABLE  # e.g. "image input not supported for this model"
			if reason == DIMENSION_MISMATCH:
				# The shared rule also matches "expects N" / AssertionError: only explicit size words mean "too large".
				return OCR_IMAGE_SIZE if _OCR_SIZE_WORDS.search(text) else OCR_MODEL_UNUSABLE
			if reason == _STORE_UNREACHABLE:
				return OCR_UNREACHABLE
			return reason
	return OCR_MODEL_UNUSABLE


def _backend_reason(text: str) -> str | None:
	"""Masked reason for a failure raised by the vector backend, ahead of the file-type rules."""
	if not _BACKEND_FAILURE.search(text):
		return None
	if _COUCHBASE_SIMILARITY.search(text):
		return BACKEND_COUCHBASE_SIMILARITY
	for pattern, reason in _PATTERNS:  # auth, quota, timeout, size, missing index keep their own sentence
		if reason not in _FILE_ONLY_REASONS and re.search(pattern, text):
			return reason
	return BACKEND_SETUP_FAILED


def friendly_reason(raw: str | None, *, source: bool = False) -> str:
	"""Map a raw error message to a short sentence a person can act on."""
	if raw in SEARCH_REASONS or raw in BACKEND_REASONS:
		return raw
	text = (raw or "").lower()
	if dims := _dimension_reason(text):
		return dims
	if backend := _backend_reason(text):
		return backend
	if _OCR_STAGE.search(text):
		return _ocr_reason(text)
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
