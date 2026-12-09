"""Compile a validated blueprint ``home`` into native workspace pieces.

The hero is a fixed server template: HTML and CSS only, no script, every value escaped.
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


def render_hero(home: dict[str, Any]) -> str:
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
