"""Recursive helpers so secrets nested inside ``advanced_config`` objects and lists are masked like top-level ones.

Stored secrets use the same shape as the config but hold only the secret leaves (lists keep their length, with
``None`` for leaves that are not secret), so a flat top-level secret is still just ``{key: value}``.
"""

from __future__ import annotations

from typing import Any

DROP = object()


def mask_nested(key: str, value: Any, mask_leaf) -> Any:
	"""Mask every string leaf under ``value``; ``mask_leaf(key, str)`` decides per leaf, nested keys apply."""
	if isinstance(value, dict):
		return {k: mask_nested(k, v, mask_leaf) for k, v in value.items()}
	if isinstance(value, list):
		return [mask_nested(key, v, mask_leaf) for v in value]
	return mask_leaf(key, value)


def extract_secrets(key: str, value: Any, mask_leaf) -> Any:
	"""The secret leaves of ``value`` in the same shape, or ``None`` if it holds none."""
	if isinstance(value, dict):
		sub = {k: s for k, v in value.items() if (s := extract_secrets(k, v, mask_leaf)) is not None}
		return sub or None
	if isinstance(value, list):
		subs = [extract_secrets(key, v, mask_leaf) for v in value]
		return subs if any(s is not None for s in subs) else None
	return value if mask_leaf(key, value) != value else None


def graft_secrets(masked: Any, secret: Any) -> Any:
	"""Put the stored ``secret`` leaves back into the masked value. Mismatched shapes keep the masked value."""
	if secret is None:
		return masked
	if isinstance(masked, dict) and isinstance(secret, dict):
		return {k: graft_secrets(v, secret.get(k)) for k, v in masked.items()}
	if isinstance(masked, list) and isinstance(secret, list):
		return [graft_secrets(v, secret[i] if i < len(secret) else None) for i, v in enumerate(masked)]
	if isinstance(masked, str) and isinstance(secret, str):
		return secret
	return masked


def has_placeholder(value: Any, placeholder: str) -> bool:
	if isinstance(value, str):
		return placeholder in value
	if isinstance(value, dict):
		return any(has_placeholder(v, placeholder) for v in value.values())
	if isinstance(value, list):
		return any(has_placeholder(v, placeholder) for v in value)
	return False


def restore_placeholders(new: Any, old: Any, placeholder: str, restore_str) -> Any:
	"""Replace placeholders in ``new`` with the stored value at the same path; ``DROP`` if nothing is stored."""
	if isinstance(new, dict):
		old = old if isinstance(old, dict) else {}
		out = {}
		for k, v in new.items():
			r = restore_placeholders(v, old.get(k), placeholder, restore_str)
			if r is not DROP:
				out[k] = r
		return out
	if isinstance(new, list):
		old = old if isinstance(old, list) else []
		items = [restore_placeholders(v, old[i] if i < len(old) else None, placeholder, restore_str) for i, v in enumerate(new)]
		return ["" if r is DROP else r for r in items]
	if isinstance(new, str) and placeholder in new:
		if old is None or old == "":
			return DROP
		return new.replace(placeholder, restore_str(old, new))
	return new
