"""Plain hints for "wrong format" validation errors: what a field expects, with an example."""

import re

_TYPE_NAME_RE = re.compile(r"is not of type (.+?)\s*$", re.S)

# Plain names for the JSON types a "wrong format" error expects.
_TYPE_WORDS = {
	"string": "text",
	"number": "a number",
	"integer": "a whole number",
	"boolean": "true or false",
	"array": "a list",
	"object": "an object with named fields",
	"null": "empty",
}

# Fields whose format is not obvious: what is allowed, with an example the model can copy.
FIELD_FORMAT_HINTS: dict[str, str] = {
	"outcome": (
		'It must be an object with a label and an optional tone, for example {"label": "Refund sent", "tone": "good"}. '
		"Allowed tones: good, neutral, bad."
	),
	"cron": 'It must be a five-part schedule such as "0 9 * * *" (every day at 9:00).',
	"time_zone": 'It must be a time zone name such as "Asia/Kolkata".',
	"options": 'It must be a list of routes, each with a name and a target step.',
}


def format_hint(field: str, msg: str) -> str:
	"""`` Expected: ...`` for a "wrong format" error: the field's own hint, else the type the schema wanted."""
	hint = FIELD_FORMAT_HINTS.get(field)
	if hint:
		return f" {hint}"
	m = _TYPE_NAME_RE.search(msg or "")
	if not m:
		return ""
	names = [n.strip().strip("'\"[] ") for n in m.group(1).split(",")]
	words = [_TYPE_WORDS.get(n, n) for n in names if n]
	return f" Expected: {' or '.join(words)}." if words else ""
