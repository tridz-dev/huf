# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Per-run template values for a ``send.message`` step (``config.parameters``).

A step reminding the owner of a record (a document-event or schedule flow) has no member to ask the token providers
about: its values are in the run. ``parameters`` lists them as literals or references (``$from`` / ``$template``). They fill
the template slots after the step's ``variables``, under the slot names ``__param0``, ``__param1``... The outbox row keeps the
references and the run's context answers them again at delivery, like the recipient and text references.
"""

from __future__ import annotations

PREFIX = "__param"
MAX_VALUE_CHARS = 1024


class ParamUnbound(Exception):
	"""A parameter did not resolve to text or a number."""

	code = "param_unbound"


def names_for(count: int) -> list[str]:
	return [f"{PREFIX}{i}" for i in range(count)]


def is_param(name: str) -> bool:
	return isinstance(name, str) and name.startswith(PREFIX)


def split_names(token_names: list[str]) -> tuple[list[str], list[str]]:
	"""``(provider tokens, parameter slots)`` of a row's slot names."""
	return [n for n in token_names if not is_param(n)], [n for n in token_names if is_param(n)]


def resolve(refs: list, resolver) -> dict[str, str]:
	"""``{slot name: text}`` from ``refs`` resolved by ``resolver`` (the run context's ``resolve``). Raises ParamUnbound."""
	values: dict[str, str] = {}
	for name, ref in zip(names_for(len(refs or [])), refs or [], strict=True):
		value = resolver(ref)
		if isinstance(value, bool) or not isinstance(value, (str, int, float)) or str(value).strip() == "":
			raise ParamUnbound(name)
		values[name] = str(value)[:MAX_VALUE_CHARS]
	return values
