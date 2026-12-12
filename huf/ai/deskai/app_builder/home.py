"""Compile a validated blueprint ``home`` into native workspace pieces.

The hero is a fixed server template: HTML and CSS plus one constant, read-only script. Model strings
reach the page only as an escaped data attribute (never inside the script); the script builds
the lists with DOM text nodes, so nothing is ever parsed as markup.
"""

from __future__ import annotations

import json
import re
import uuid
from html import escape
from typing import Any
from urllib.parse import urlencode

HERO_CSS = """
.huf-home{--huf-muted:color-mix(in srgb,var(--text-color) 76%,var(--bg-color));--huf-late:color-mix(in srgb,#b42318 62%,var(--text-color));display:flex;flex-direction:column;gap:20px;padding:8px 0;color:var(--text-color);font-size:14px;line-height:1.4}
.huf-home a{text-decoration:none}
.huf-home__primary,.huf-home__peer,.huf-home__link,.huf-stat{box-sizing:border-box;border-radius:var(--border-radius-md)}
.huf-home__primary{display:inline-flex;align-items:center;justify-content:center;min-height:56px;padding:0 32px;font-size:18px;font-weight:600;border:1px solid var(--text-color);background:var(--text-color);color:var(--bg-color);width:fit-content}
.huf-home__panel{display:flex;flex-direction:column;gap:12px;padding:20px;border:1px solid var(--border-color);border-radius:var(--border-radius-lg,var(--border-radius-md));background:var(--card-bg,var(--bg-color))}
.huf-home__title{margin:0;font-size:18px;font-weight:600;line-height:1.3;color:var(--text-color)}
.huf-home__subtitle{margin:0;font-size:14px;line-height:1.5;color:var(--huf-muted)}
.huf-home__actions{display:flex;flex-wrap:wrap;align-items:center;gap:12px}
.huf-home__main{display:contents}
.huf-home__peer{display:inline-flex;align-items:center;justify-content:center;min-height:44px;padding:0 20px;font-size:14px;font-weight:500;border:1px solid var(--border-color);background:var(--btn-default-bg);color:var(--text-color)}
.huf-home__group{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;font-size:14px}
.huf-home__label{font-size:14px;font-weight:600;color:var(--text-color);min-width:72px}
.huf-home__link{display:inline-flex;align-items:center;min-height:36px;padding:0 14px;font-size:14px;border:1px solid var(--border-color);background:transparent;color:var(--text-color)}
.huf-home__link:hover,.huf-stat:hover{background:var(--btn-default-bg)}
.huf-home__stats{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
.huf-stat{display:flex;flex-direction:column;gap:2px;padding:16px;min-height:40px;background:var(--card-bg,var(--bg-color));border:1px solid var(--border-color);color:var(--text-color)}
.huf-stat__value{font-size:24px;font-weight:600;line-height:1.2}
.huf-stat__label{font-size:14px;color:var(--huf-muted)}
.huf-home__lists{display:flex;flex-direction:column;gap:20px}
.huf-list{border:1px solid var(--border-color);border-radius:var(--border-radius-md);padding:16px}
.huf-list__head{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px 16px;margin-bottom:8px}
.huf-list__title{margin:0;font-size:16px;font-weight:600;color:var(--text-color)}
.huf-list__all{font-size:14px;font-weight:500;color:var(--text-color);text-decoration:underline;min-height:32px;display:inline-flex;align-items:center}
.huf-list__rows{list-style:none;margin:0;padding:0}
.huf-list__cols,.huf-list__link{display:grid;grid-template-columns:minmax(0,1fr) 120px 104px;align-items:center;gap:4px 16px}
.huf-list__cols{padding:4px 0 6px;font-size:13px;font-weight:600;color:var(--huf-muted)}
@media (min-width:481px){.huf-list--nodate .huf-list__cols,.huf-list--nodate .huf-list__link{grid-template-columns:minmax(0,1fr) 104px}.huf-list--nostatus .huf-list__cols,.huf-list--nostatus .huf-list__link{grid-template-columns:minmax(0,1fr) 120px}.huf-list--nodate.huf-list--nostatus .huf-list__cols,.huf-list--nodate.huf-list--nostatus .huf-list__link{grid-template-columns:minmax(0,1fr)}}
.huf-list__row{border-top:1px solid var(--border-color)}
.huf-list__link{min-height:48px;padding:8px 0;color:var(--text-color)}
.huf-list__link:hover .huf-list__name{text-decoration:underline}
.huf-list__text{display:flex;flex-direction:column;gap:2px;min-width:0}
.huf-list__name{font-size:14px;font-weight:500;overflow-wrap:anywhere}
.huf-list__meta,.huf-list__date{font-size:13px;color:var(--huf-muted)}
.huf-list__date{white-space:nowrap}
.huf-list__k{display:none}
.huf-list__badges{display:flex;gap:6px;flex-wrap:wrap}
.huf-list__badge{font-size:13px;font-weight:600;padding:2px 10px;border-radius:999px;border:1px solid var(--border-color);background:var(--btn-default-bg);color:var(--text-color);white-space:nowrap}
.huf-list__badge--late{border-color:var(--huf-late);color:var(--huf-late)}
.huf-list__empty{font-size:14px;color:var(--text-color);padding:8px 0;margin:0}
.huf-list__empty a{font-weight:600;color:var(--text-color);text-decoration:underline}
@media (min-width:1024px){.huf-home__stats{grid-template-columns:repeat(4,minmax(0,1fr))}.huf-home__lists{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));align-items:stretch}.huf-list__slot{display:flex;flex-direction:column}.huf-list__slot>*{flex:1 1 auto}.huf-list__slot:last-child:nth-child(odd){grid-column:1/-1}}
@media (min-width:992px){.huf-home__group--nav{display:none}}
@media (min-width:481px){.huf-list__meta{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
@media (max-width:480px){.huf-home__panel{padding:16px}.huf-home__actions{flex-direction:column;align-items:stretch}.huf-home__primary,.huf-home__peer{width:100%;box-sizing:border-box;min-height:48px}.huf-home__main{flex-direction:column}.huf-home__main .huf-home__peer:nth-child(n+3){display:none}.huf-home__link{min-height:40px}.huf-home__label{width:100%}.huf-list__cols{display:none}.huf-list__link{grid-template-columns:minmax(0,1fr) auto}.huf-list__date{grid-column:1/-1;order:3}.huf-list__k{display:inline}}
""".strip()


def slug(name: str) -> str:
	return name.lower().replace(" ", "-")


def href(item: dict[str, Any]) -> str:
	"""Build a server-side route: new form, filtered list (simple '=' only) or plain list."""
	base = f"/desk/{slug(item['doctype'])}"
	if item.get("open") == "new":
		return f"{base}/new"
	filters = item.get("filters") or []
	if filters and all(
		op == "=" and isinstance(value, str | int | float) and not isinstance(value, bool)
		for _, op, value in filters
	):
		return f"{base}?{urlencode([(field, str(value)) for field, _, value in filters])}"
	return base


def sentence(text: str) -> str:
	"""Display casing: sentence case, keeping acronyms and words with digits as written."""
	words = str(text).split()
	out = []
	for n, word in enumerate(words):
		keep = (len(word) > 1 and word.isupper()) or any(c.isdigit() for c in word)
		word = word if keep else word.lower()
		out.append(word[:1].upper() + word[1:] if n == 0 else word)
	return " ".join(out)


def _link(item: dict[str, Any], css: str) -> str:
	return f'<a class="{css}" href="{escape(href(item), quote=True)}">{escape(sentence(item["label"]), quote=True)}</a>'


HERO_SCRIPT = r"""
(function () {
	var holder = root_element.querySelector("[data-huf-lists]");
	var statbox = root_element.querySelector("[data-huf-counts]");
	var configs = [];
	var counts = [];
	try { configs = holder ? JSON.parse(holder.getAttribute("data-huf-lists")) || [] : []; } catch (e) { configs = []; }
	try { counts = statbox ? JSON.parse(statbox.getAttribute("data-huf-counts")) || [] : []; } catch (e) { counts = []; }
	function el(tag, cls, text) {
		var node = document.createElement(tag);
		if (cls) { node.className = cls; }
		if (text !== undefined && text !== null) { node.textContent = String(text); }
		return node;
	}
	function link(cls, href, text) {
		var a = el("a", cls, text);
		a.setAttribute("href", href);
		return a;
	}
	var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
	var CLOSED = ["returned", "closed", "done", "completed", "cancelled", "canceled", "resolved", "paid", "fulfilled", "rejected", "archived"];
	function when(value) {
		var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(value || ""));
		if (!m) { return ""; }
		return Number(m[3]) + " " + MONTHS[Number(m[2]) - 1] + " " + m[1];
	}
	function late(cfg, row) {
		var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(cfg.date ? row[cfg.date] || "" : ""));
		if (!cfg.overdue || !m) { return false; }
		if (cfg.status && CLOSED.indexOf(String(row[cfg.status] || "").toLowerCase()) !== -1) { return false; }
		var due = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
		var now = new Date();
		return due < new Date(now.getFullYear(), now.getMonth(), now.getDate());
	}
	function first(row, keys) {
		for (var i = 0; i < keys.length; i++) { if (keys[i] && row[keys[i]]) { return row[keys[i]]; } }
		return "";
	}
	function render(cfg, rows) {
		var box = el("section", "huf-list");
		box.setAttribute("aria-label", cfg.label);
		var head = el("div", "huf-list__head");
		head.appendChild(el("h3", "huf-list__title", cfg.label));
		var all = link("huf-list__all", cfg.all_href, "View all");
		all.setAttribute("aria-label", "View all " + cfg.doctype_label);
		head.appendChild(all);
		box.appendChild(head);
		if (!rows.length) {
			var primary = root_element.querySelector(".huf-home__primary");
			var same = primary && String(primary.textContent).trim().toLowerCase() === String(cfg.new_label).trim().toLowerCase();
			var empty = el("p", "huf-list__empty", same ? "Nothing here yet." : "Nothing here yet. ");
			if (!same) { empty.appendChild(link("", cfg.new_href, cfg.new_label)); }
			box.appendChild(empty);
			return box;
		}
		var showDate = !!cfg.date && rows.some(function (row) { return !!when(row[cfg.date]); });
		var showStatus = !!cfg.status && rows.some(function (row) { return row[cfg.status] !== undefined && row[cfg.status] !== null && String(row[cfg.status]).trim() !== ""; });
		if (!showDate) { box.className += " huf-list--nodate"; }
		if (!showStatus) { box.className += " huf-list--nostatus"; }
		var cols = el("div", "huf-list__cols");
		cols.setAttribute("aria-hidden", "true");
		cols.appendChild(el("span", "", cfg.title_label));
		if (showDate) { cols.appendChild(el("span", "", cfg.date_label)); }
		if (showStatus) { cols.appendChild(el("span", "", cfg.status_label)); }
		box.appendChild(cols);
		var ul = el("ul", "huf-list__rows");
		rows.forEach(function (row) {
			var li = el("li", "huf-list__row");
			var a = link("huf-list__link", cfg.route + "/" + encodeURIComponent(row.name), "");
			var text = el("span", "huf-list__text");
			text.appendChild(el("span", "huf-list__name", first(row, (cfg.title === "name" ? [] : [cfg.title]).concat(cfg.link_aliases)) || row.name));
			var bits = [];
			var who = first(row, cfg.link_aliases.slice(1));
			if (who) { bits.push(who); }
			if (bits.length) { text.appendChild(el("span", "huf-list__meta", bits.join(" \u00b7 "))); }
			a.appendChild(text);
			if (showDate) {
				var stamp = el("span", "huf-list__date", "");
				var meta = when(row[cfg.date]);
				if (meta) {
					stamp.appendChild(el("span", "huf-list__k", cfg.date_label + ": "));
					stamp.appendChild(document.createTextNode(meta));
				}
				a.appendChild(stamp);
			}
			var badges = el("span", "huf-list__badges");
			if (late(cfg, row)) { badges.appendChild(el("span", "huf-list__badge huf-list__badge--late", "Overdue")); }
			if (showStatus && row[cfg.status]) { badges.appendChild(el("span", "huf-list__badge", row[cfg.status])); }
			if (badges.childNodes.length) { a.appendChild(badges); }
			li.appendChild(a);
			ul.appendChild(li);
		});
		box.appendChild(ul);
		return box;
	}
	if (statbox) {
		statbox.textContent = "";
		counts.forEach(function (cfg) {
			var tile = link("huf-stat", cfg.href, "");
			var value = el("span", "huf-stat__value", "\u2026");
			tile.appendChild(value);
			tile.appendChild(el("span", "huf-stat__label", cfg.label));
			statbox.appendChild(tile);
			frappe.call({
				method: "frappe.client.get_count",
				args: { doctype: cfg.doctype, filters: cfg.filters },
				callback: function (r) { value.textContent = r && r.message !== undefined && r.message !== null ? String(r.message) : "\u2013"; },
				error: function () { value.textContent = "\u2013"; }
			});
		});
	}
	if (!holder) { return; }
	holder.textContent = "";
	configs.forEach(function (cfg) {
		var slot = el("div", "huf-list__slot");
		slot.appendChild(el("p", "huf-list__empty", "Loading " + cfg.label + "..."));
		holder.appendChild(slot);
		frappe.call({
			method: "frappe.client.get_list",
			args: { doctype: cfg.doctype, filters: cfg.filters, fields: cfg.fields, order_by: cfg.order_by, limit_page_length: 5 },
			callback: function (r) { slot.replaceChildren(render(cfg, (r && r.message) || [])); },
			error: function () {
				var msg = el("p", "huf-list__empty", "You can't see " + cfg.label + ". ");
				msg.appendChild(link("", cfg.all_href, "Open " + cfg.doctype_label));
				slot.replaceChildren(msg);
			}
		});
	});
})();
""".strip()


def list_config(item: dict[str, Any], fields: list[dict[str, Any]], title_field: str | None, new_label: str, link_titles: dict[str, str] | None = None) -> dict[str, Any]:
	"""Per-list settings for the script, resolved server-side from DocType fields (no model code)."""
	by_name = {f["fieldname"]: f for f in fields}
	filtered = {row[0] for row in item.get("filters", [])}
	dates = [f["fieldname"] for f in fields if f["fieldtype"] in ("Date", "Datetime")]
	date = next((d for d in dates if d in filtered), None) or (dates[0] if dates else None)
	selects = [f["fieldname"] for f in fields if f["fieldtype"] == "Select"]
	status = "status" if by_name.get("status", {}).get("fieldtype") == "Select" else (selects[0] if selects else None)
	title = title_field if title_field in by_name else "name"
	columns = list(dict.fromkeys(["name", title, status, date]))
	columns = [c for c in columns if c]
	aliases = []
	for n, (link, target_title) in enumerate((link_titles or {}).items()):
		if n < 2 and link in by_name and re.fullmatch(r"\w+", link) and re.fullmatch(r"\w+", target_title):
			columns.append(f"{link}.{target_title} as huf_t{n}")
			aliases.append(f"huf_t{n}")
	overdue = bool(date) and (date in filtered or re.search(r"due|deadline|expir|end", date) is not None)
	label_of = lambda name: by_name.get(name, {}).get("label") or name  # noqa: E731
	return {
		"label": sentence(item["label"]),
		"doctype": item["doctype"],
		"doctype_label": sentence(item["doctype"]),
		"title_label": sentence(label_of(title)) if title != "name" else "Name",
		"status_label": sentence(label_of(status)) if status else "Status",
		"route": f"/desk/{slug(item['doctype'])}",
		"all_href": href({"doctype": item["doctype"], "filters": item.get("filters", [])}),
		"new_href": f"/desk/{slug(item['doctype'])}/new",
		"new_label": sentence(new_label),
		"filters": filters_json(item["doctype"], item.get("filters", [])),
		"fields": json.dumps(columns),
		"order_by": f"`tab{item['doctype']}`.`{date or 'modified'}` desc",
		"title": title,
		"status": status,
		"date": date,
		"date_label": sentence(label_of(date)) if date else "",
		"link_aliases": aliases,
		"overdue": overdue,
	}


def count_config(item: dict[str, Any]) -> dict[str, Any]:
	return {
		"label": sentence(item["label"]),
		"doctype": item["doctype"],
		"filters": json.loads(filters_json(item["doctype"], item.get("filters", []))),
		"href": href(item),
	}


def _group(label: str, items: list[dict[str, str]], css: str = "huf-home__link", extra: str = "") -> str:
	chips = "".join(
		f'<a class="{css}" href="{escape(i["href"], quote=True)}">{escape(sentence(i["label"]), quote=True)}</a>' for i in items
	)
	return f'<div class="huf-home__group{extra}"><span class="huf-home__label">{escape(label)}</span>{chips}</div>'


def _target(item: dict[str, Any]) -> str:
	"""Canonical destination of an action: doctype, new-or-list and filters, whatever its label says."""
	filters = json.dumps(sorted(item.get("filters") or [], key=str), default=str)
	return f"{item.get('doctype')}|{'new' if item.get('open') == 'new' else 'list'}|{filters}"


def dedupe_actions(
	home: dict[str, Any], nav_hrefs: set[str] | None = None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
	"""Main and setup actions without repeats of the primary, an earlier action or a nav-group link."""
	seen = {_target(primary)} if (primary := home.get("primary")) else set()
	taken = {href(primary)} if primary else set()
	taken |= nav_hrefs or set()
	out: dict[str, list[dict[str, Any]]] = {"main": [], "setup": []}
	for action in home.get("actions", []):
		key = _target(action)
		if key in seen or href(action) in taken:
			continue
		seen.add(key)
		taken.add(href(action))
		out.setdefault(action["group"], []).append(action)
	return out["main"], out["setup"]


def render_hero(
	home: dict[str, Any],
	lists: list[dict[str, Any]] | None = None,
	counts: list[dict[str, Any]] | None = None,
	reports: list[dict[str, str]] | None = None,
	records: list[dict[str, str]] | None = None,
	*,
	title: str = "",
) -> str:
	parts = ['<div class="huf-home">']
	main, setup = dedupe_actions(home, {r["href"] for r in [*(reports or []), *(records or [])] if r.get("href")})
	panel = []
	if title:
		panel.append(f'<h2 class="huf-home__title">{escape(str(title), quote=True)}</h2>')
	if subtitle := home.get("subtitle"):
		panel.append(f'<p class="huf-home__subtitle">{escape(str(subtitle), quote=True)}</p>')
	row = []
	if primary := home.get("primary"):
		row.append(_link(primary, "huf-home__primary"))
	if main:
		row.append(
			'<div class="huf-home__main">' + "".join(_link(a, "huf-home__peer") for a in main) + "</div>"
		)
	if row:
		panel.append('<div class="huf-home__actions">' + "".join(row) + "</div>")
	if panel:
		parts.append('<section class="huf-home__panel">' + "".join(panel) + "</section>")
	if counts:
		payload = escape(json.dumps(counts, ensure_ascii=False, separators=(",", ":")), quote=True)
		parts.append(f'<div class="huf-home__stats" data-huf-counts="{payload}"></div>')
	if lists:
		payload = escape(json.dumps(lists, ensure_ascii=False, separators=(",", ":")), quote=True)
		parts.append(f'<div class="huf-home__lists" data-huf-lists="{payload}"></div>')
	if setup:
		parts.append(_group("Setup", [{"label": a["label"], "href": href(a)} for a in setup]))
	if reports:
		parts.append(_group("Reports", reports, extra=" huf-home__group--nav"))
	if records:
		parts.append(_group("Records", records, extra=" huf-home__group--nav"))
	parts.append("</div>")
	return "".join(parts)


def filters_json(doctype: str, filters: list[list[Any]]) -> str:
	"""Frappe filter rows: [doctype, field, operator, value]; timespan is spelled natively."""
	rows = [[doctype, field, "Timespan" if op == "timespan" else op, value] for field, op, value in filters]
	return json.dumps(rows, ensure_ascii=False, separators=(",", ":"))


def block(kind: str, data: dict[str, Any]) -> dict[str, Any]:
	return {"id": uuid.uuid4().hex[:12], "type": kind, "data": data}


def header_block(text: str) -> dict[str, Any]:
	return block("header", {"text": f'<span class="h4"><b>{escape(text)}</b></span>', "col": 12})
