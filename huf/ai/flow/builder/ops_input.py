"""Input normalisation for patch operations sent by a model."""

from __future__ import annotations

import json
from typing import Any

from huf.ai.flow.builder.patch import PatchError


def coerce_ops(ops: Any) -> Any:
	"""Accept what a model really sends: a list, a JSON string of a list, or a list of JSON-string items.

	Anything that cannot be decoded raises :class:`PatchError` ``INVALID_OP`` with the item index.
	"""
	if isinstance(ops, str):
		try:
			ops = json.loads(ops)
		except ValueError:
			raise PatchError("INVALID_OP", "'ops' must be a list of operation objects (or a JSON-encoded list).") from None
		if isinstance(ops, dict):
			ops = [ops]
	if not isinstance(ops, (list, tuple)):
		return ops
	out = []
	for index, item in enumerate(ops):
		if isinstance(item, str):
			try:
				item = json.loads(item)
			except ValueError:
				exc = PatchError("INVALID_OP", f"Operation {index} is a string that is not valid JSON; send an object like {{\"op\": \"add_node\", ...}}.")
				exc.op_index = index
				raise exc from None
		out.append(item)
	return out
