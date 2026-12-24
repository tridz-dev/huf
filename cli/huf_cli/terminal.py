"""Make text from the site safe to print."""

from __future__ import annotations

import re

# Control characters can move the cursor, rewrite earlier lines or set the clipboard; the direction marks
# can make an address read differently from what it is; a lone surrogate cannot be printed at all.
_UNSAFE_RE = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u061c\u200e\u200f\u2028-\u202e\u2066-\u2069\ud800-\udfff]")


def clean(value) -> str:
	"""Text that may span lines, such as an answer."""
	return _UNSAFE_RE.sub("", str(value))


def clean_line(value) -> str:
	"""Text for a single line, so that it cannot add lines that look like our own."""
	return " ".join(clean(value).split())
