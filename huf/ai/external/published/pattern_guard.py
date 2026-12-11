# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Refuse published-schema regexes that can backtrack catastrophically.

Python ``re`` has no timeout, and caller-controlled strings are matched against a published
schema's ``pattern`` keywords and ``patternProperties`` keys. This conservative check rejects
the classic shape behind most ReDoS: a quantified group that itself contains a quantifier,
such as ``(a+)+``, ``(\\w*)*`` or ``(x+y?){2,}``. It is deliberately simple and may refuse a
harmless pattern; publishers can rewrite such a pattern without the nested repetition.
"""

from __future__ import annotations

import re

_BRACE = re.compile(r"\{(\d*)(,?)(\d*)\}")


def _quantifier_at(pattern: str, i: int) -> bool:
	"""A repeating quantifier (``*``, ``+`` or ``{n,m}`` allowing more than one) at ``i``."""
	if i >= len(pattern):
		return False
	if pattern[i] in "*+":
		return True
	m = _BRACE.match(pattern, i)
	if not m:
		return False
	low, comma, high = m.groups()
	if not comma:
		return bool(low) and int(low) > 1
	return not high or int(high) > 1


def has_nested_quantifier(pattern: str) -> bool:
	stack = [False]  # per open group: does it contain a repeating quantifier?
	i, in_class = 0, False
	while i < len(pattern):
		c = pattern[i]
		if c == "\\":
			i += 2
			continue
		if in_class:
			in_class = c != "]"
			i += 1
			continue
		if c == "[":
			in_class = True
		elif c == "(":
			stack.append(False)
		elif c == ")" and len(stack) > 1:
			inner = stack.pop()
			if inner and _quantifier_at(pattern, i + 1):
				return True
			stack[-1] = stack[-1] or inner or _quantifier_at(pattern, i + 1)
		elif _quantifier_at(pattern, i):
			stack[-1] = True
		i += 1
	return False


def unsafe_patterns(schema) -> list[str]:
	"""Every ``pattern`` value or ``patternProperties`` key in ``schema`` that looks unsafe."""
	found, stack = [], [schema]
	while stack:
		node = stack.pop()
		if isinstance(node, list):
			stack.extend(node)
			continue
		if not isinstance(node, dict):
			continue
		pattern = node.get("pattern")
		if isinstance(pattern, str) and has_nested_quantifier(pattern):
			found.append(pattern)
		props = node.get("patternProperties")
		if isinstance(props, dict):
			found.extend(k for k in props if has_nested_quantifier(k))
		stack.extend(node.values())
	return found
