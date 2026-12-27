"""Is a flow definition the one already stored? Compared as data, so spacing and key order do not count."""

from __future__ import annotations

import json


def same_definition(stored, incoming) -> bool:
	"""True when both definitions (JSON text or dicts) parse to the same graph. Anything unparsable is "different"."""
	try:
		a = json.loads(stored) if isinstance(stored, str) else stored
		b = json.loads(incoming) if isinstance(incoming, str) else incoming
	except (TypeError, ValueError):
		return False
	return a is not None and a == b
