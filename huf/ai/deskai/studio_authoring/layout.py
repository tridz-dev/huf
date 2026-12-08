"""Compile typed Studio pages to the installed native component contract."""

# ruff: noqa: TRY003

from __future__ import annotations

import hashlib

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring.component_packaging import COMPONENT_ID

# Verified in Studio's json_types/studio/{TextBlock,Repeater}.json and
# json_types/frappeui/Button.json, plus the installed runtime implementations.
_TEXT_SIZES = {"heading": "text-2xl", "intro": "text-p-base"}


def compile_plan(plan: dict) -> list[dict]:
	"""Compile every normalized page and return its native blocks and resources."""
	pages = plan["pages"]
	compiled = []
	for page in pages:
		blocks, resources = compile_page(plan, page)
		compiled.append({"id": page["id"], "route": page["route"], "blocks": blocks, "resources": resources})
	return compiled


def compile_page(plan: dict, page: dict) -> tuple[list[dict], list[dict]]:
	"""Compile a page into responsive native blocks and verified data sources."""
	bindings = {item["id"]: item for item in plan["bindings"]}
	actions = {item["id"]: item for item in plan["actions"]}
	children = [_text("page-heading", page["title"], "h1", _TEXT_SIZES["heading"])]
	navigation = [item for item in plan["pages"] if item["route"] != page["route"]]
	if navigation:
		children.append(
			{
				"componentId": "page-navigation",
				"componentName": "div",
				"originalElement": "nav",
				"baseStyles": {"display": "flex", "flexWrap": "wrap", "gap": "8px"},
				"mobileStyles": {"gap": "6px"},
				"children": [
					{
						"componentId": f"navigate-{target['id']}",
						"componentName": "Button",
						"componentProps": {
							"label": target["title"],
							"route": target["route"],
							"variant": "outline",
							"size": "sm",
						},
					}
					for target in navigation
				],
			}
		)
	resources = []
	resource_ids = set()
	for index, block in enumerate(page["layout"], start=1):
		kind = block["kind"]
		if kind == "heading":
			children.append(_text(f"heading-{index}", block["text"], "h2", "text-xl"))
		elif kind == "record_list":
			binding = bindings[block["binding"]]
			if binding["id"] not in resource_ids:
				resources.append(_resource(plan, page, binding))
				resource_ids.add(binding["id"])
			children.append(_record_list(binding, index))
		elif kind == "action_button":
			action = actions.get(block["action"])
			if action is None:
				raise ContractError("Studio action does not resolve to a fixed lending control")
			children.append(_lending_controls(block["action"], action, index))
	return [_root(page, children)], resources


def _root(page: dict, children: list[dict]) -> dict:
	return {
		"componentId": "root",
		"componentName": "div",
		"blockName": "body",
		"originalElement": "body",
		"baseStyles": {
			"minHeight": "100%",
			"width": "inherit",
			"backgroundColor": "var(--surface-base)",
		},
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
				"children": children,
			}
		],
	}


def _record_list(binding: dict, index: int) -> dict:
	data_key = "name" if "name" in binding["fields"] else binding["fields"][0]
	return {
		"componentId": f"records-{index}",
		"componentName": "Repeater",
		"componentProps": {
			"data": f"{{{{ {binding['id']}.data }}}}",
			"dataKey": data_key,
			"emptyStateMessage": f"No {binding['doctype'].lower()} records to show yet.",
		},
		"baseStyles": {"width": "100%"},
		"mobileStyles": {"width": "100%"},
		"children": [
			{
				"componentId": f"record-card-{index}",
				"componentName": "div",
				"baseStyles": {
					"display": "flex",
					"flexDirection": "column",
					"gap": "8px",
					"padding": "16px",
					"border": "1px solid var(--outline-gray-2)",
					"borderRadius": "8px",
				},
				"mobileStyles": {"width": "100%", "padding": "12px"},
				"children": [
					_text(
						f"record-{index}-{field_index}",
						f"{{{{ dataItem.{field} }}}}",
						"p",
						"text-p-base",
					)
					for field_index, field in enumerate(binding["fields"], start=1)
				],
			}
		],
	}


def _resource(plan: dict, page: dict, binding: dict) -> dict:
	identity = ":".join((plan["app"]["slug"], page["id"], binding["id"]))
	resource_id = f"deskai-{hashlib.sha256(identity.encode()).hexdigest()}"
	return {
		"name": resource_id,
		"resource_type": "Document List",
		"resource_name": binding["id"],
		"document_type": binding["doctype"],
		"fields": binding["fields"],
		"filters": {field: [operator, value] for field, operator, value in binding["filters"]},
		"limit": binding["limit"],
		"sort_field": binding["sort"]["field"],
		"sort_order": binding["sort"]["order"],
		"auto": 1,
	}


def _lending_controls(action_id: str, action: dict, index: int) -> dict:
	if action_id not in {"issue_book", "return_book"} or action.get("id") != action_id:
		raise ContractError("Studio action does not resolve to a fixed lending control")
	return {
		"componentId": f"lending-controls-{index}",
		"componentName": COMPONENT_ID,
		"isStudioComponent": True,
		"componentProps": {"actions": [action_id]},
		"baseStyles": {"width": "100%"},
	}


def _text(block_id: str, text: str, tag: str, size: str) -> dict:
	return {
		"componentId": block_id,
		"componentName": "TextBlock",
		"componentProps": {"text": text, "tag": tag, "fontSize": size},
	}
