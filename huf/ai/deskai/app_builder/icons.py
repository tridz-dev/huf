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
	("maintenance", "calendar-check"), ("book", "book-open"), ("library", "book-open"), ("borrow", "users"),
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


# Action and role nouns beat the shared domain noun ("Book Loan" is a loan, not a book). Ranked: earlier first.
ROLE_ICONS: tuple[tuple[str, tuple[str, ...]], ...] = (
	("loan", ("arrow-left-right", "hand-coins")), ("lending", ("hand-coins", "arrow-left-right")),
	("borrower", ("users", "user-round")), ("visit", ("calendar-check", "calendar-clock")),
	("claim", ("receipt", "receipt-text")), ("asset", ("package", "laptop")),
	("category", ("tags", "folder-tree")), ("location", ("map-pin", "map")),
	("book", ("book-open", "book-text", "book-copy")), ("equipment", ("wrench", "settings")),
)
# Neutral names used when every keyword candidate is taken; all distinct from Home.
GENERIC_POOL = (
	"file-text", "folder", "layers", "clipboard-list", "archive", "bookmark", "tag", "box", "puzzle", "shapes",
	"star", "flag", "circle-dot", "hexagon", "gem", "files", "notebook-text", "boxes", "briefcase", "package",
)
HEADER_POOL = ("layout-dashboard", "app-window", "library", "briefcase", "layers", "shapes")
HOME_CANDIDATES = (HOME_ICON, "layout-dashboard", "door-open")
CHART_FALLBACKS = (
	REPORT_ICON, "chart-bar", "chart-line", "chart-area", "chart-spline", "chart-scatter", "chart-no-axes-column",
	"chart-bar-big", "chart-column-big", "chart-no-axes-combined", "chart-candlestick", "chart-network",
)
# Report intent (regex over the name, then over the filters) -> candidates; earlier intents win.
REPORT_INTENTS: tuple[tuple[str, tuple[str, ...]], ...] = (
	(r"overdue|\blate\b|past due|expired|delinquen", ("alarm-clock", "triangle-alert")),
	(r"\bdue\b|this week|next week|upcoming|today|this month", ("calendar-days", "calendar-clock")),
	(r"\bactive\b|\bopen\b|on loan|outstanding|current|in progress", ("list-checks", "list-todo")),
	(r"pending|approval|awaiting|waiting|to approve", ("hourglass", "clipboard-check")),
	(r"history|returned|closed|completed|archive|past", ("history", "circle-check")),
	(r"by status|summary|breakdown|by \w+|per \w+|overview|total", ("chart-pie",)),
)
_ALTERNATES = {"book-open": ("library", "book-text"), "wrench": ("settings", "hammer")}


def _words(text: str) -> list[str]:
	return _WORDS.findall(str(text).lower())


def _stems(word: str) -> tuple[str, ...]:
	return (word, word[:-3] + "y" if word.endswith("ies") else word[:-1] if word.endswith("s") else word)


def _doctype_candidates(name: str) -> list[str]:
	"""Role nouns first (in rank order), then the domain keyword icon of the last matching word."""
	stems = {stem for word in _words(name) for stem in _stems(word)}
	out = [icon for word, candidates in ROLE_ICONS if word in stems for icon in candidates]
	if icon := keyword_icon(name):
		out.append(icon)
	return out


def _report_candidates(name: str, filters: Any = None) -> list[str]:
	text = " ".join(_words(name))
	filter_text = " ".join(_words(" ".join(str(part) for flt in filters or () for part in flt)))
	out: list[str] = []
	for haystack in (text, filter_text):
		for pattern, candidates in REPORT_INTENTS:
			if re.search(pattern, haystack):
				out += candidates
	return out + list(CHART_FALLBACKS)


def _row_candidates(row: dict[str, Any], blueprint_names: tuple[str, ...] = ()) -> list[str]:
	kind, name = row.get("kind", "doctype"), row.get("name", "")
	if kind == "home":
		return list(HOME_CANDIDATES)
	if kind == "report":
		return _report_candidates(name, row.get("filters"))
	if kind == "header":
		first = keyword_icon(name, *blueprint_names)
		return [*([first, *_ALTERNATES.get(first, ())] if first else []), *HEADER_POOL]
	return _doctype_candidates(name) + [RECORD_ICON]


def assign_unique_icons(rows: list[dict[str, Any]]) -> list[str]:
	"""One valid icon per row, none repeated. Rows are ``{kind, name, icon?, filters?}`` with kind one of
	header, home, doctype or report. Explicit valid icons are kept (the later duplicate moves on to its next
	candidate); the rest are guessed from the name, role nouns before domain nouns, in this order: home,
	DocTypes, reports, header, so the header yields to the rows it describes.
	"""
	valid = valid_icons()
	chosen: list[str | None] = [None] * len(rows)
	taken: set[str] = set()
	for index, row in enumerate(rows):
		if is_valid(row.get("icon")) and row["icon"] not in taken:
			chosen[index] = row["icon"]
			taken.add(row["icon"])
	names = tuple(r.get("name", "") for r in rows if r.get("kind", "doctype") == "doctype")
	order = {"home": 0, "doctype": 1, "report": 2, "header": 3}
	pending = [i for i in range(len(rows)) if chosen[i] is None]
	for index in sorted(pending, key=lambda i: (order.get(rows[i].get("kind", "doctype"), 1), i)):
		row = rows[index]
		pool = GENERIC_POOL if row.get("kind") != "report" else CHART_FALLBACKS
		candidates = [*_row_candidates(row, names), *pool, *sorted(valid)]
		icon = next((c for c in candidates if c in valid and c not in taken), None) or DEFAULT_ICON
		chosen[index] = icon
		taken.add(icon)
	return [icon or DEFAULT_ICON for icon in chosen]


def blueprint_rows(blueprint: dict[str, Any]) -> list[dict[str, Any]]:
	"""Header, Home, DocTypes then reports of a blueprint, as ``assign_unique_icons`` rows."""
	return [
		{"kind": "header", "name": blueprint["title"], "icon": blueprint.get("icon")},
		{"kind": "home", "name": "Home", "icon": HOME_ICON},
		*({"kind": "doctype", "name": d["name"], "icon": d.get("icon")} for d in blueprint["doctypes"]),
		*(
			{"kind": "report", "name": r["name"], "icon": r.get("icon"), "filters": r.get("filters")}
			for r in blueprint.get("reports", [])
		),
	]


def blueprint_icons(blueprint: dict[str, Any]) -> dict[str, Any]:
	"""``{header, home, doctypes: {name: icon}, reports: {name: icon}}``, all distinct."""
	rows = blueprint_rows(blueprint)
	picked = assign_unique_icons(rows)
	out: dict[str, Any] = {"header": picked[0], "home": picked[1], "doctypes": {}, "reports": {}}
	for row, icon in zip(rows[2:], picked[2:]):
		out["doctypes" if row["kind"] == "doctype" else "reports"][row["name"]] = icon
	return out


def dedupe_explicit(blueprint: dict[str, Any]) -> None:
	"""Rewrite, in place, explicit icons that repeat inside the app."""
	rows = blueprint_rows(blueprint)
	picked = assign_unique_icons(rows)
	for row, icon, holder in zip(rows, picked, [blueprint, None, *blueprint["doctypes"]]):
		if holder is not None and is_valid(row.get("icon")):
			holder["icon"] = icon


def icon_change_notes(submitted: dict[str, Any], reviewed: dict[str, Any]) -> list[str]:
	"""One line per explicit icon the review replaced because it repeated another in the same app."""
	notes = []
	if submitted.get("icon") and reviewed.get("icon") and submitted["icon"] != reviewed["icon"]:
		notes.append(f"App icon {submitted['icon']} was already used; changed to {reviewed['icon']}.")
	was = {d.get("name"): d.get("icon") for d in submitted.get("doctypes", []) if isinstance(d, dict)}
	for row in reviewed.get("doctypes", []):
		if was.get(row["name"]) and row.get("icon") and was[row["name"]] != row["icon"]:
			notes.append(f"{row['name']} icon {was[row['name']]} was already used; changed to {row['icon']}.")
	return notes


def app_icon(blueprint: dict[str, Any]) -> str:
	return blueprint_icons(blueprint)["header"]


def doctype_icon(row: dict[str, Any]) -> str:
	return pick_icon(row.get("icon"), row["name"], default=RECORD_ICON)
