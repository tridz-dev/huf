"""Convert a reviewed page outline to editable native Studio draft blocks."""

# ruff: noqa: TRY003

from __future__ import annotations

import re

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring.layout import compile_plan as compile_typed_plan
from huf.ai.deskai.studio_authoring.validator import validate_typed_plan

_SLUG = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")


def validate_plan(plan: object, *, existing_app: bool = False) -> dict:
	if isinstance(plan, dict) and plan.get("version") == 2:
		return validate_typed_plan(plan, existing_app=existing_app)
	_object(plan, {"title", "slug", "pages"})
	title = _text(plan["title"], 80)
	slug = _slug(plan["slug"])
	pages = []
	routes = set()
	for page in _items(plan["pages"], 8):
		_object(page, {"title", "route", "intro", "sections"})
		route = page["route"]
		if route != "/":
			if not isinstance(route, str) or not route.startswith("/"):
				raise ContractError("Use a slash followed by a page route")
			_slug(route[1:])
		if route in routes:
			raise ContractError("Page routes must be unique")
		routes.add(route)
		sections = []
		for section in _items(page["sections"], 12):
			_object(section, {"heading", "body"})
			sections.append({"heading": _text(section["heading"], 100), "body": _text(section["body"], 600)})
		pages.append(
			{
				"title": _text(page["title"], 80),
				"route": route,
				"intro": _text(page["intro"], 300),
				"sections": sections,
			}
		)
	if "/" not in routes:
		raise ContractError("Include a home page at /")
	if len({page["title"].casefold() for page in pages}) != len(pages):
		raise ContractError("Page titles must be unique")
	return {"title": title, "slug": slug, "pages": sorted(pages, key=lambda page: page["route"] != "/")}


def compile_page(page: dict) -> list[dict]:
	"""Use Studio's root, TextBlock and responsive style contract."""
	sections = [
		{
			"componentId": f"section-{index}",
			"componentName": "div",
			"originalElement": "section",
			"baseStyles": {
				"display": "flex",
				"flexDirection": "column",
				"gap": "8px",
				"paddingTop": "20px",
				"borderTop": "1px solid var(--outline-gray-1)",
			},
			"children": [
				_text_block(f"label-{index}", item["heading"], "h2", "text-lg"),
				_text_block(f"body-{index}", item["body"], "p", "text-p-base"),
			],
		}
		for index, item in enumerate(page["sections"], start=1)
	]
	return [
		{
			"componentId": "root",
			"componentName": "div",
			"blockName": "body",
			"originalElement": "body",
			"baseStyles": {"minHeight": "100%", "width": "inherit", "backgroundColor": "var(--surface-base)"},
			"children": [
				{
					"componentId": "content",
					"componentName": "div",
					"originalElement": "main",
					"baseStyles": {
						"display": "flex",
						"flexDirection": "column",
						"gap": "24px",
						"maxWidth": "940px",
						"margin": "0 auto",
						"padding": "40px 20px",
						"color": "var(--ink-gray-8)",
					},
					"mobileStyles": {"padding": "24px 12px", "gap": "20px"},
					"children": [
						_text_block("page-heading", page["title"], "h1", "text-3xl"),
						_text_block("page-intro", page["intro"], "p", "text-p-base"),
						*sections,
					],
				}
			],
		}
	]


def _text_block(block_id, text, tag, size):
	return {
		"componentId": block_id,
		"componentName": "TextBlock",
		"componentProps": {
			"text": text,
			"tag": tag,
			"fontSize": size,
		},
	}


def _object(value, keys):
	if not isinstance(value, dict) or set(value) != keys:
		raise ContractError(f"Expected these keys: {', '.join(sorted(keys))}")


def _items(value, limit):
	if not isinstance(value, list) or not 1 <= len(value) <= limit:
		raise ContractError(f"Expected a list containing between 1 and {limit} items")
	return value


def _text(value, limit):
	if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit or any(c in value for c in "<>{}"):
		raise ContractError(f"Expected plain text of up to {limit} characters")
	return value.strip()


def _slug(value):
	if not isinstance(value, str) or len(value) > 48 or not _SLUG.fullmatch(value):
		raise ContractError("Use lowercase letters, numbers and hyphens in routes")
	return value
