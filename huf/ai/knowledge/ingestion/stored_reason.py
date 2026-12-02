"""The plain reason stored in ``error_message`` fields. Raw exception text never goes there."""

import re

from huf.ai.knowledge.library.reasons import friendly_reason

_GENERIC = "We could not read this file."
# JSON, paths, URLs, library names, tracebacks: anything that is exception text rather than a sentence.
_RAW = re.compile(r"[{}\[\]]|traceback|litellm|https?://|(^|\s)/[\w.-]+/|\\|\.py\b|\bline \d+\b|\bat 0x", re.I)


def is_raw(text: str) -> bool:
	return bool(_RAW.search(text)) or len(text) > 200


def plain_reason(exc: BaseException) -> str:
	"""Short sentence for any exception: the shared mapper first, a clean own message second, else generic."""
	text = str(exc).strip()
	mapped = friendly_reason(text or exc.__class__.__name__)
	if mapped != _GENERIC:
		return mapped
	if text and not is_raw(text):
		return text
	return _GENERIC
