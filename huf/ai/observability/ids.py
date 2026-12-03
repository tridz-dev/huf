"""W3C trace-context identifiers: generation, validation and ``traceparent`` (de)serialisation.

Pure functions with no Frappe dependency, so they are safe in any process (web, RQ worker, runner).
"""

import re
import secrets

TRACE_ID_HEX_LEN = 32
SPAN_ID_HEX_LEN = 16
TRACE_FIELDS = ("trace_id", "span_id", "parent_span_id")

_TRACE_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_SPAN_ID_RE = re.compile(r"^[0-9a-f]{16}$")
_TRACEPARENT_RE = re.compile(r"^([0-9a-f]{2})-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})(-.*)?$")
_INVALID_TRACE_ID = "0" * TRACE_ID_HEX_LEN
_INVALID_SPAN_ID = "0" * SPAN_ID_HEX_LEN


def new_trace_id() -> str:
	trace_id = secrets.token_hex(TRACE_ID_HEX_LEN // 2)
	return trace_id if trace_id != _INVALID_TRACE_ID else new_trace_id()


def new_span_id() -> str:
	span_id = secrets.token_hex(SPAN_ID_HEX_LEN // 2)
	return span_id if span_id != _INVALID_SPAN_ID else new_span_id()


def is_valid_trace_id(value) -> bool:
	return isinstance(value, str) and bool(_TRACE_ID_RE.match(value)) and value != _INVALID_TRACE_ID


def is_valid_span_id(value) -> bool:
	return isinstance(value, str) and bool(_SPAN_ID_RE.match(value)) and value != _INVALID_SPAN_ID


def format_traceparent(trace_id: str, span_id: str, sampled: bool = True) -> str:
	if not (is_valid_trace_id(trace_id) and is_valid_span_id(span_id)):
		raise ValueError("invalid trace_id or span_id for traceparent")  # noqa: TRY003
	return f"00-{trace_id}-{span_id}-{'01' if sampled else '00'}"


def parse_traceparent(value) -> dict | None:
	"""Return ``{trace_id, parent_span_id, sampled}`` or None for anything malformed.

	Follows W3C: version ``ff`` is invalid; version ``00`` must have exactly four parts; future
	versions may carry extra trailing parts. Input is normalised to lower case.
	"""
	if not isinstance(value, str):
		return None
	match = _TRACEPARENT_RE.match(value.strip().lower())
	if not match:
		return None
	version, trace_id, span_id, flags, rest = match.groups()
	if version == "ff" or (version == "00" and rest):
		return None
	if not (is_valid_trace_id(trace_id) and is_valid_span_id(span_id)):
		return None
	return {"trace_id": trace_id, "parent_span_id": span_id, "sampled": bool(int(flags, 16) & 1)}
