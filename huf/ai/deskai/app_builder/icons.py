"""Icons for generated apps: the real desk icon set, a domain keyword map and one consistent color.

The desk draws icons from the Lucide sprite shipped with Frappe; a name that is not in it renders as
the default icon. Everything here is pure (the sprite is read from disk once), so it can be used by
validation, the schema and the build without a database.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

import frappe

DEFAULT_ICON = "layout-grid"
RECORD_ICON = "file-text"
REPORT_ICON = "chart-column"
HOME_ICON = "house"
COLOR = "blue"  # one color for the workspace indicator and the desktop icon

_SPRITE = ("public", "icons", "lucide", "icons.svg")
_ID = re.compile(r'id="icon-([a-z0-9-]+)"')
_WORDS = re.compile(r"[a-z0-9]+")

# Domain word (a whole word or its plural) -> Lucide icon. First match wins, so specific words come first.
KEYWORD_ICONS: tuple[tuple[str, str], ...] = (
	("maintenance", "calendar-check"), ("book", "book-open"), ("library", "book-open"), ("loan", "book-open"), ("borrow", "book-open"), ("lending", "book-open"),
	("equipment", "wrench"), ("tool", "wrench"), ("repair", "wrench"), ("facility", "building-2"), ("facilities", "building-2"),
	("inspection", "clipboard-check"), ("checklist", "list-checks"),
	("expense", "receipt"), ("claim", "receipt"), ("reimbursement", "receipt"), ("invoice", "receipt"), ("bill", "receipt"),
	("payment", "credit-card"), ("budget", "wallet"), ("finance", "banknote"), ("payroll", "banknote"), ("salary", "banknote"),
	("task", "list-checks"), ("ticket", "ticket"), ("issue", "bug"), ("support", "message-square"),
	("inventory", "boxes"), ("stock", "boxes"), ("warehouse", "warehouse"), ("asset", "laptop"), ("device", "monitor"),
	("order", "shopping-cart"), ("sale", "shopping-cart"), ("purchase", "shopping-cart"), ("shop", "store"), ("store", "store"),
	("delivery", "truck"), ("shipment", "truck"), ("vehicle", "car"), ("fleet", "car"), ("travel", "plane"), ("trip", "plane"),
	("student", "graduation-cap"), ("course", "graduation-cap"), ("class", "graduation-cap"), ("school", "graduation-cap"),
	("patient", "stethoscope"), ("clinic", "stethoscope"), ("health", "heart-pulse"), ("medicine", "pill"),
	("room", "bed"), ("booking", "calendar-days"), ("reservation", "calendar-days"), ("appointment", "calendar-days"),
	("event", "calendar-days"), ("schedule", "calendar-days"), ("shift", "clock"), ("attendance", "clock"), ("leave", "calendar-days"),
	("employee", "users"), ("staff", "users"), ("member", "users"), ("borrower", "users"), ("customer", "users"), ("client", "handshake"),
	("visitor", "users"), ("contact", "users"), ("lead", "handshake"), ("project", "briefcase"), ("contract", "file-text"),
	("legal", "scale"), ("document", "file-text"), ("farm", "sprout"), ("crop", "sprout"), ("food", "utensils"), ("kitchen", "utensils"),
	("factory", "factory"), ("production", "factory"), ("product", "package"), ("item", "package"), ("quality", "shield-check"),
)


@lru_cache(maxsize=1)
def valid_icons() -> frozenset[str]:
	"""Names the desk can draw, read from the Frappe sprite (a built-in set if it cannot be read)."""
	try:
		with open(frappe.get_app_path("frappe", *_SPRITE), encoding="utf-8") as sprite:
			names = frozenset(_ID.findall(sprite.read()))
	except OSError:
		names = frozenset()
	return names or frozenset({DEFAULT_ICON, RECORD_ICON, REPORT_ICON, HOME_ICON, *(icon for _, icon in KEYWORD_ICONS)})


def is_valid(name: Any) -> bool:
	return isinstance(name, str) and name in valid_icons()


def icon_problem(value: Any) -> str | None:
	"""Why ``value`` is not a usable icon, or None when it is."""
	if is_valid(value):
		return None
	if not isinstance(value, str):
		return f"expected a Lucide icon name such as 'book-open', got {value!r}"
	near = sorted(name for name in valid_icons() if value and (value in name or name in value))[:6]
	hint = f"; similar: {', '.join(near)}" if near else "; use a lowercase Lucide name such as 'book-open', 'wrench' or 'receipt'"
	return f"got {value!r}, which is not an available icon{hint}"


def keyword_icon(*texts: str) -> str | None:
	"""First text with a known word wins; inside a text the last word (the noun) is tried first."""
	table = dict(reversed(KEYWORD_ICONS))
	for text in texts:
		for word in reversed(_WORDS.findall(str(text).lower())):
			for stem in (word, word[:-3] + "y" if word.endswith("ies") else word[:-1] if word.endswith("s") else word):
				if (icon := table.get(stem)) and is_valid(icon):
					return icon
	return None


def pick_icon(declared: Any, *texts: str, default: str = DEFAULT_ICON) -> str:
	"""The declared icon when valid, else one guessed from domain words, else ``default``; never empty."""
	if is_valid(declared):
		return declared
	return keyword_icon(*texts) or default


def app_icon(blueprint: dict[str, Any]) -> str:
	names = [d["name"] for d in blueprint["doctypes"]]
	return pick_icon(blueprint.get("icon"), blueprint["title"], *names)


def doctype_icon(row: dict[str, Any]) -> str:
	return pick_icon(row.get("icon"), row["name"], default=RECORD_ICON)
