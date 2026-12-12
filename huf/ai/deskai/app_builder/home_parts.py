"""Pure home-page compilation helpers for generated apps (no database access)."""

from __future__ import annotations

import copy
from typing import Any
from urllib.parse import quote, urlencode

from huf.ai.deskai.app_builder import home as home_compiler
from huf.ai.deskai.app_builder.validation import MAX_HOME_COUNTS, MAX_HOME_LISTS


def _first_data(fields: list[dict[str, Any]]) -> str | None:
	return next((f["fieldname"] for f in fields if f["fieldtype"] == "Data"), None)


def _title_field(row: dict[str, Any], fields: list[dict[str, Any]], doctypes: dict[str, Any]) -> str | None:
	"""Pick a readable title_field; a Link-only DocType gets a hidden Data ``title`` via fetch_from.

	Frappe accepts any fieldname as title_field, but a Link field would show the raw linked ID.
	fetch_from copies the linked record's own title into a Data field on save, the native way to
	build a title (no custom code). Appends the field to ``fields`` when needed.
	"""
	if data := _first_data(fields):
		return data
	taken = {f["fieldname"] for f in fields}
	for field in fields:
		if field["fieldtype"] != "Link":
			continue
		target = doctypes.get(field.get("options"))
		source = _first_data([_plain(f) for f in target["fields"]]) if target else None
		if source:
			name = next(n for n in ("title", "record_title") if n not in taken)
			fields.append(
				{
					"fieldname": name,
					"label": "Title",
					"fieldtype": "Data",
					"hidden": 1,
					"read_only": 1,
					"fetch_from": f"{field['fieldname']}.{source}",
				}
			)
			return name
	return None


def _plain(field: dict[str, Any]) -> dict[str, Any]:
	return {"fieldname": field["fieldname"], "fieldtype": field["fieldtype"]}


def _is_relative_report(row: dict) -> bool:
	return any(operator == "before_today" for _, operator, _ in row["filters"])


def _hero_links(blueprint: dict[str, Any]) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
	"""Report and record links the hero renders (what the native Reports/Records tiles used to be)."""
	seen_labels, seen_hrefs = _home_destinations(blueprint["home"])
	records = [
		{"label": d["name"], "href": _slug_href(d["name"])}
		for d in blueprint["doctypes"]
		if _slug_href(d["name"]) not in seen_hrefs
	]
	reports = []
	for report in blueprint["reports"]:
		if report["name"].strip().lower() in seen_labels:
			continue
		if _is_relative_report(report):
			target = "/desk/huf_relative_report?" + urlencode({"report_id": report["name"]})
		else:
			target = "/desk/query-report/" + quote(report["name"])
		reports.append({"label": display_label(report["name"]), "href": target})
	return reports, records


MIN_HOME_COUNTS = 3
MIN_HOME_LISTS = 2


def _fill_home_depth(blueprint: dict[str, Any]) -> dict[str, Any]:
	"""Return a copy of home topped up to a few counts and lists; the approved blueprint is untouched."""
	home = copy.deepcopy(blueprint["home"])
	names = [d["name"] for d in blueprint["doctypes"]]
	counts, lists = home.setdefault("counts", []), home.setdefault("lists", [])
	labels = {str(i.get("label", "")).strip().lower() for i in counts + lists}
	counted = {i["doctype"] for i in counts}
	for name in names:
		if len(counts) >= min(MIN_HOME_COUNTS, MAX_HOME_COUNTS):
			break
		label = display_label(name, "DocType")
		if name in counted or label.lower() in labels:
			continue
		counts.append({"label": label, "doctype": name})
		counted.add(name)
		labels.add(label.lower())
	primary = home.get("primary")
	order = ([primary["doctype"]] if primary and primary.get("doctype") in names else []) + names
	listed = {i["doctype"] for i in lists}
	for name in order:
		if len(lists) >= min(MIN_HOME_LISTS, MAX_HOME_LISTS):
			break
		label = f"Recently updated {display_label(name, 'DocType').lower()}"
		if name in listed or label.lower() in labels:
			continue
		lists.append({"label": label, "doctype": name})
		listed.add(name)
		labels.add(label.lower())
	return home


def _list_config(item: dict[str, Any], blueprint: dict[str, Any]) -> dict[str, Any]:
	row = next((d for d in blueprint["doctypes"] if d["name"] == item["doctype"]), None)
	fields = [_plain(f) | {"label": f["label"], "options": f.get("options")} for f in row["fields"]] if row else []
	title_field = _title_field(row, fields, {d["name"]: d for d in blueprint["doctypes"]}) if row else None
	primary = blueprint["home"].get("primary")
	label = primary["label"] if primary and primary["doctype"] == item["doctype"] and primary.get("open") == "new" else f"New {item['doctype']}"
	by_name = {d["name"]: d for d in blueprint["doctypes"]}
	links = {}
	for f in row["fields"] if row else []:
		target = by_name.get(f.get("options")) if f["fieldtype"] == "Link" else None
		if target and (src := _first_data([_plain(x) for x in target["fields"]])):
			links[f["fieldname"]] = src
	return home_compiler.list_config(item, fields, title_field, label, links)


def _slug_href(doctype: str) -> str:
	return f"/desk/{home_compiler.slug(doctype)}"


def _home_destinations(home: dict[str, Any] | None) -> tuple[set[str], set[str]]:
	"""Labels and plain list routes the home already offers, so shortcuts never repeat them."""
	labels: set[str] = set()
	hrefs: set[str] = set()
	if not home:
		return labels, hrefs
	items = [*home.get("lists", []), *home.get("counts", []), *home.get("actions", [])]
	if home.get("primary"):
		items.append(home["primary"])
	for item in items:
		labels.add(item["label"].strip().lower())
		if item.get("open") != "new" and not item.get("filters"):
			hrefs.add(home_compiler.href(item))
	return labels, hrefs


def _plural(word: str) -> str:
	low = word.lower()
	if low.endswith(("s", "x", "z", "ch", "sh")):
		return word + "es" if not low.endswith("s") else word
	if low.endswith("y") and low[-2:-1] not in "aeiou":
		return word[:-1] + "ies"
	return word + "s"


def display_label(label: str, kind: str = "Report") -> str:
	"""Sentence-case display label; DocType shortcuts name a collection, so the last word is plural."""
	text = home_compiler.sentence(label)
	if kind == "DocType" and text:
		head, _, tail = text.rpartition(" ")
		text = f"{head} {_plural(tail)}".strip()
	return text
