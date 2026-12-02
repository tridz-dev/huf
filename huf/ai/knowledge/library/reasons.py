"""Plain-language reasons for knowledge failures. Never returns raw exception text."""

import re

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


def friendly_reason(raw: str | None, *, source: bool = False) -> str:
	"""Map a raw error message to a short sentence a person can act on."""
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
