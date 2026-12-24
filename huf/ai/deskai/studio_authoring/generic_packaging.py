"""Package Huf's generic actions component and render its instances (create_doc, set_field, transition)."""

# ruff: noqa: TRY003

from pathlib import Path
from typing import Any

import frappe

from huf.ai.deskai.contracts import ContractError

COMPONENT_ID = "huf_generic_actions"
COMPONENT_NAME = "Huf Generic Actions"
SOURCE_STAMP = "/* HUF_OWNED_COMPONENT_SOURCE:huf_generic_actions:v1 */"
SOURCE_PATH = Path(__file__).with_name("components") / "generic_actions.js"


def generic_component(ctx, spec: dict, block_id: str, extra: dict) -> dict:
	"""One component instance bound to an approved action. Props are display only; the server re-reads the stored spec."""
	from huf.ai.deskai.studio_authoring.generic_actions import field_defs

	props = {"app": ctx.plan["app"]["slug"], "action": spec["id"], "kind": spec["kind"], "label": spec["label"], **extra}
	if spec["kind"] == "create_doc":
		props["fields"] = field_defs(spec["doctype"], spec["fields"])
	return {"componentId": block_id, "componentName": COMPONENT_ID, "isStudioComponent": True, "componentProps": props}


def read_source() -> str:
	try:
		source = SOURCE_PATH.read_text(encoding="utf-8")
	except OSError as exc:
		raise ContractError("Huf generic actions component source is unavailable") from exc
	if not source.startswith(SOURCE_STAMP + "\n"):
		raise ContractError("Huf generic actions component source stamp is invalid")
	return source


def preflight_generic_component(app_name: str) -> None:
	if not frappe.db.exists("DocType", "Studio Component"):
		raise ContractError("Studio custom components are unavailable on this site")
	read_source()
	if frappe.db.exists("Studio Component", f"{app_name}/{COMPONENT_ID}"):
		raise ContractError("The Huf generic actions component already exists for this Studio app")


def package_generic_component(app_name: str) -> None:
	app = frappe.get_doc("Studio App", app_name)
	app.check_permission("write")
	if int(app.is_standard or 0):
		raise ContractError("Huf component packaging supports private database-backed Studio apps only")
	frappe.get_doc(
		{
			"doctype": "Studio Component",
			"component_id": COMPONENT_ID,
			"component_name": COMPONENT_NAME,
			"studio_app": app.name,
			"block": frappe.as_json(_component_block()),
			"script": read_source(),
		}
	).insert()


def _event(script: str) -> dict:
	return {"click": {"event": "click", "action": "Run Script", "script": script}}


def _component_block() -> dict[str, Any]:
	from huf.ai.deskai.studio_authoring.blocks._render import mark_containers  # _render imports this module

	field_input = {
		"componentId": "generic-field-input",
		"componentName": "TextInput",
		"visibilityCondition": "{{ dataItem.fieldtype !== 'Select' }}",
		"baseStyles": {"fontSize": "14px"},
		"componentProps": {"size": "lg", "label": "{{ dataItem.label }}", "type": "{{ inputType(dataItem.fieldtype) }}", "placeholder": "{{ placeholderFor(dataItem) }}", "modelValue": "{{ fieldText(dataItem) }}"},
		"componentEvents": {"update:modelValue": {"event": "update:modelValue", "action": "Run Script", "script": "function handleEvent(value) { setValue(dataItem.fieldname, value) }"}},
	}
	field_select = {
		"componentId": "generic-field-select",
		"componentName": "Select",
		"visibilityCondition": "{{ dataItem.fieldtype === 'Select' }}",
		"baseStyles": {"fontSize": "14px"},
		"componentProps": {"label": "{{ dataItem.label }}", "options": "{{ selectOptions(dataItem.options) }}", "modelValue": "{{ values[dataItem.fieldname] }}"},
		"componentEvents": {"update:modelValue": {"event": "update:modelValue", "action": "Run Script", "script": "function handleEvent(value) { setValue(dataItem.fieldname, value) }"}},
	}
	scrim = {
		"componentId": "generic-scrim",
		"componentName": "div",
		"visibilityCondition": "{{ open }}",
		"baseStyles": {"position": "fixed", "top": "0px", "right": "0px", "bottom": "0px", "left": "0px", "zIndex": "49", "backgroundColor": "rgba(0, 0, 0, 0.4)"},
		"componentEvents": _event("open.value = false"),
	}
	panel = {
		"componentId": "generic-panel",
		"componentName": "div",
		"visibilityCondition": "{{ open }}",
		"baseStyles": {
			"position": "fixed", "top": "50%", "left": "50%", "transform": "translate(-50%, -50%)",
			"width": "min(440px, calc(100vw - 24px))", "maxHeight": "calc(100vh - 48px)", "overflowY": "auto", "zIndex": "50",
			"display": "flex", "flexDirection": "column", "gap": "16px", "padding": "20px",
			"backgroundColor": "var(--surface-base)", "border": "1px solid var(--outline-gray-2)", "borderRadius": "16px", "textAlign": "left",
		},
		"tabletStyles": {"top": "auto", "bottom": "0px", "left": "0px", "transform": "none", "width": "100%", "maxHeight": "85vh", "borderRadius": "16px 16px 0px 0px"},
		"children": [
			{"componentId": "generic-heading", "componentName": "TextBlock", "componentProps": {"text": "{{ props.label }}", "tag": "h2", "fontSize": "text-xl"}},
			{"componentId": "generic-fields", "componentName": "Repeater", "componentProps": {"data": "{{ props.fields }}", "dataKey": "fieldname"}, "baseStyles": {"display": "flex", "flexDirection": "column", "flexWrap": "nowrap", "gap": "12px", "width": "100%"}, "children": [{"componentId": "generic-field", "componentName": "div", "children": [field_input, field_select]}]},
			{"componentId": "generic-submit", "componentName": "Button", "mobileStyles": {"minHeight": "44px"}, "componentProps": {"label": "{{ props.label }}", "variant": "solid"}, "componentEvents": _event("submit()")},
			{"componentId": "generic-status", "componentName": "TextBlock", "componentProps": {"text": "{{ statusMessage }}", "tag": "p", "fontSize": "text-p-base"}},
			{"componentId": "generic-close", "componentName": "Button", "mobileStyles": {"minHeight": "44px"}, "componentProps": {"label": "Close", "variant": "ghost"}, "componentEvents": _event("open.value = false")},
		],
	}
	block = {
		"componentId": "huf-generic-actions-root",
		"componentName": "div",
		"originalElement": "div",
		"children": [
			{
				"componentId": "generic-trigger",
				"componentName": "div",
				"visibilityCondition": "{{ props.kind === 'create_doc' }}",
				"baseStyles": {"display": "flex", "flexDirection": "column", "alignItems": "center"},
				"children": [
					{"componentId": "generic-trigger-button", "componentName": "Button", "baseStyles": {"minHeight": "36px", "fontSize": "14px"}, "mobileStyles": {"minHeight": "44px"}, "componentProps": {"label": "{{ props.trigger || props.label }}", "variant": "{{ props.variant || 'solid' }}"}, "componentEvents": _event("open.value = !open.value")},
					scrim,
					panel,
				],
			},
			{
				"componentId": "generic-row",
				"componentName": "div",
				"visibilityCondition": "{{ props.kind !== 'create_doc' }}",
				"baseStyles": {"display": "flex", "flexDirection": "column", "alignItems": "flex-end", "gap": "4px"},
				"children": [
					{"componentId": "generic-row-button", "componentName": "Button", "baseStyles": {"minHeight": "32px", "fontSize": "14px"}, "mobileStyles": {"minHeight": "44px"}, "componentProps": {"label": "{{ props.label }}", "variant": "subtle", "size": "md"}, "componentEvents": _event("submit()")},
					{"componentId": "generic-row-status", "componentName": "TextBlock", "componentProps": {"text": "{{ statusMessage }}", "tag": "p", "fontSize": "text-sm"}},
				],
			},
		],
	}
	return mark_containers([block])[0]
