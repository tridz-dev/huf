# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Per-run template values for a ``send.message`` step (``config.parameters``).

A step reminding the owner of a record (a document-event or schedule flow) has no member to ask the token providers
about: its values are in the run. ``parameters`` lists them as literals or references (``$from`` / ``$template``). They fill
the template slots after the step's ``variables``, under the slot names ``__param0``, ``__param1``... The outbox row keeps the
references and the run's context answers them again at delivery, like the recipient and text references.

For a template with NAMED parameters, ``parameters`` may instead be a map ``{template parameter name: value}`` (Q-55); its
slots are ``__param:<name>`` and the send hands Meta ``{name: value}``.
"""

from __future__ import annotations

import re

PREFIX = "__param"
NAMED_PREFIX = "__param:"
MAX_VALUE_CHARS = 1024
NAME_RE = re.compile(r"^[a-z_][a-z0-9_]{0,59}$")  # Meta's rule for a NAMED template parameter


class ParamUnbound(Exception):
	"""A parameter did not resolve to text or a number."""

	code = "param_unbound"


def names_for(params) -> list[str]:
	"""Slot names for a count, a list of values (``__param0``...) or a ``{name: value}`` map (``__param:<name>``)."""
	if isinstance(params, dict):
		return [f"{NAMED_PREFIX}{name}" for name in params]
	count = params if isinstance(params, int) else len(params or [])
	return [f"{PREFIX}{i}" for i in range(count)]


def template_name(slot: str) -> str:
	"""The name a NAMED template knows a slot by: ``__param:first_name`` -> ``first_name``; anything else unchanged."""
	return slot[len(NAMED_PREFIX):] if isinstance(slot, str) and slot.startswith(NAMED_PREFIX) else slot


def valid_names(params: dict) -> bool:
	return all(isinstance(k, str) and NAME_RE.match(k) for k in params)


def is_param(name: str) -> bool:
	return isinstance(name, str) and name.startswith(PREFIX)


def split_names(token_names: list[str]) -> tuple[list[str], list[str]]:
	"""``(provider tokens, parameter slots)`` of a row's slot names."""
	return [n for n in token_names if not is_param(n)], [n for n in token_names if is_param(n)]


def resolve(refs: list, resolver) -> dict[str, str]:
	"""``{slot name: text}`` from ``refs`` resolved by ``resolver`` (the run context's ``resolve``). Raises ParamUnbound."""
	values: dict[str, str] = {}
	items = list(refs.values()) if isinstance(refs, dict) else list(refs or [])
	for name, ref in zip(names_for(refs), items, strict=True):
		value = resolver(ref)
		if isinstance(value, bool) or not isinstance(value, (str, int, float)) or str(value).strip() == "":
			raise ParamUnbound(name)
		values[name] = str(value)[:MAX_VALUE_CHARS]
	return values
