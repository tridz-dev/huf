"""Compile a validated blueprint ``home`` into native workspace pieces.

The hero is a fixed server template: HTML and CSS plus one constant, read-only script. Model strings
reach the page only as an escaped data attribute (never inside the script); the script builds
the lists with DOM text nodes, so nothing is ever parsed as markup.
"""

from __future__ import annotations

import json
import uuid
from html import escape
from typing import Any
from urllib.parse import urlencode

HERO_CSS = """
.huf-home{display:flex;flex-direction:column;gap:16px;padding:8px 0;color:var(--text-color);font-size:14px}
.huf-home a{text-decoration:none}
.huf-home__primary,.huf-home__peer,.huf-home__link{box-sizing:border-box;border-radius:var(--border-radius-md)}
.huf-home__primary{display:inline-flex;align-items:center;justify-content:center;min-height:56px;padding:0 32px;font-size:18px;font-weight:600;border:1px solid var(--text-color);background:var(--text-color);color:var(--bg-color);width:fit-content}
.huf-home__main{display:flex;flex-wrap:wrap;gap:12px}
.huf-home__peer{display:inline-flex;align-items:center;justify-content:center;min-height:44px;padding:0 20px;font-size:14px;font-weight:500;border:1px solid var(--border-color);background:var(--btn-default-bg);color:var(--text-color)}
.huf-home__setup{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;font-size:13px}
.huf-home__setup-label{font-size:13px;font-weight:500;color:var(--text-color)}
.huf-home__link{display:inline-flex;align-items:center;min-height:32px;padding:0 12px;font-size:13px;border:1px solid var(--border-color);background:transparent;color:var(--text-color)}
.huf-home__link:hover{background:var(--btn-default-bg)}
.huf-home__lists{display:flex;flex-direction:column;gap:20px}
.huf-list{border:1px solid var(--border-color);border-radius:var(--border-radius-md);padding:16px}
.huf-list__head{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px 16px;margin-bottom:8px}
.huf-list__title{margin:0;font-size:16px;font-weight:600;color:var(--text-color)}
.huf-list__all{font-size:14px;font-weight:500;color:var(--text-color);text-decoration:underline;min-height:32px;display:inline-flex;align-items:center}
.huf-list__rows{list-style:none;margin:0;padding:0}
.huf-list__row{border-top:1px solid var(--border-color)}
.huf-list__link{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:4px 12px;min-height:48px;padding:8px 0;color:var(--text-color)}
.huf-list__link:hover .huf-list__name{text-decoration:underline}
.huf-list__text{display:flex;flex-direction:column;gap:2px;min-width:0}
.huf-list__name{font-size:14px;font-weight:500;overflow-wrap:anywhere}
.huf-list__meta{font-size:13px;color:var(--text-muted)}
.huf-list__badge{font-size:12px;font-weight:600;padding:2px 10px;border-radius:999px;border:1px solid var(--border-color);background:var(--btn-default-bg);color:var(--text-color);white-space:nowrap}
.huf-list__empty{font-size:14px;color:var(--text-color);padding:8px 0}
.huf-list__empty a{font-weight:600;color:var(--text-color);text-decoration:underline}
@media (max-width:480px){.huf-home__primary,.huf-home__peer{width:100%;box-sizing:border-box;min-height:48px}.huf-home__main{flex-direction:column}.huf-home__link{min-height:40px;font-size:14px}.huf-home__setup{font-size:14px}.huf-home__setup-label{width:100%}}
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


def _link(item: dict[str, Any], css: str) -> str:
	return f'<a class="{css}" href="{escape(href(item), quote=True)}">{escape(item["label"], quote=True)}</a>'


HERO_SCRIPT = """
(function () {
	var holder = root_element.querySelector("[data-huf-lists]");
	if (!holder) { return; }
	var configs = [];
	try { configs = JSON.parse(holder.getAttribute("data-huf-lists")) || []; } catch (e) { return; }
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
	function when(value) {
		if (!value) { return ""; }
		try { return frappe.datetime.str_to_user(String(value).slice(0, 10)); } catch (e) { return String(value); }
	}
	function render(cfg, rows) {
		var box = el("section", "huf-list");
		box.setAttribute("aria-label", cfg.label);
		var head = el("div", "huf-list__head");
		head.appendChild(el("h3", "huf-list__title", cfg.label));
		head.appendChild(link("huf-list__all", cfg.all_href, "View all " + cfg.doctype + " records"));
		box.appendChild(head);
		if (!rows.length) {
			var empty = el("p", "huf-list__empty", "Nothing here yet. ");
			empty.appendChild(link("", cfg.new_href, cfg.new_label));
			box.appendChild(empty);
			return box;
		}
		var ul = el("ul", "huf-list__rows");
		rows.forEach(function (row) {
			var li = el("li", "huf-list__row");
			var a = link("huf-list__link", cfg.route + "/" + encodeURIComponent(row.name), "");
			var text = el("span", "huf-list__text");
			text.appendChild(el("span", "huf-list__name", row[cfg.title] || row.name));
			var meta = when(cfg.date ? row[cfg.date] : "");
			if (meta) { text.appendChild(el("span", "huf-list__meta", cfg.date_label + ": " + meta)); }
			a.appendChild(text);
			if (cfg.status && row[cfg.status]) { a.appendChild(el("span", "huf-list__badge", row[cfg.status])); }
			li.appendChild(a);
			ul.appendChild(li);
		});
		box.appendChild(ul);
		return box;
	}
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
				msg.appendChild(link("", cfg.all_href, "Open " + cfg.doctype));
				slot.replaceChildren(msg);
			}
		});
	});
})();
""".strip()


def list_config(item: dict[str, Any], fields: list[dict[str, Any]], title_field: str | None, new_label: str) -> dict[str, Any]:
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
	label_of = lambda name: by_name.get(name, {}).get("label") or name  # noqa: E731
	return {
		"label": item["label"],
		"doctype": item["doctype"],
		"route": f"/desk/{slug(item['doctype'])}",
		"all_href": href({"doctype": item["doctype"], "filters": item.get("filters", [])}),
		"new_href": f"/desk/{slug(item['doctype'])}/new",
		"new_label": new_label,
		"filters": filters_json(item["doctype"], item.get("filters", [])),
		"fields": json.dumps(columns),
		"order_by": f"`tab{item['doctype']}`.`{date or 'modified'}` desc",
		"title": title,
		"status": status,
		"date": date,
		"date_label": label_of(date) if date else "",
	}


def render_hero(home: dict[str, Any], lists: list[dict[str, Any]] | None = None) -> str:
	parts = ['<div class="huf-home">']
	if primary := home.get("primary"):
		parts.append(_link(primary, "huf-home__primary"))
	actions = home.get("actions", [])
	main = [a for a in actions if a["group"] == "main"]
	setup = [a for a in actions if a["group"] == "setup"]
	if main:
		parts.append(
			'<div class="huf-home__main">' + "".join(_link(a, "huf-home__peer") for a in main) + "</div>"
		)
	if setup:
		parts.append(
			'<div class="huf-home__setup"><span class="huf-home__setup-label">Setup</span>'
			+ "".join(_link(a, "huf-home__link") for a in setup)
			+ "</div>"
		)
	if lists:
		payload = escape(json.dumps(lists, ensure_ascii=False, separators=(",", ":")), quote=True)
		parts.append(f'<div class="huf-home__lists" data-huf-lists="{payload}"></div>')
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
