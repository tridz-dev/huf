"""Package Huf-owned fixed components into private database-backed Studio apps."""

# ruff: noqa: TRY003

from pathlib import Path
from typing import Any

import frappe

from huf.ai.deskai.contracts import ContractError

COMPONENT_ID = "huf_lending_controls"
COMPONENT_NAME = "Huf Lending Controls"
SOURCE_STAMP = "/* HUF_OWNED_COMPONENT_SOURCE:huf_lending_controls:v1 */"
SOURCE_PATH = Path(__file__).with_name("components") / "lending_controls.js"


def package_lending_component(app_name: str) -> dict[str, Any]:
	"""Install Huf's fixed lending component in one private Studio app.

	The app name is the only variable input. Source, component identity and the
	Studio component script are owned by this module and are never proposal data.
	"""
	if not isinstance(app_name, str) or not app_name.strip():
		raise ContractError("app_name must be a non-empty Studio App name")
	app = frappe.get_doc("Studio App", app_name.strip())
	app.check_permission("write")
	if int(app.is_standard or 0):
		raise ContractError("Huf component packaging supports private database-backed Studio apps only")
	_preflight_lending_component(app.name)

	script = _read_owned_source()
	name = f"{app.name}/{COMPONENT_ID}"
	created = False
	if frappe.db.exists("Studio Component", name):
		component = frappe.get_doc("Studio Component", name)
		component.check_permission("write")
		if component.component_id != COMPONENT_ID or component.studio_app != app.name:
			raise ContractError("The fixed Huf component identity is already owned by another app")
		if not isinstance(component.script, str) or not component.script.startswith(SOURCE_STAMP):
			raise ContractError("The existing component is not stamped as Huf-owned source")
		component.block = frappe.as_json(_component_block())
		component.script = script
		component.save()
	else:
		component = frappe.get_doc(
			{
				"doctype": "Studio Component",
				"component_id": COMPONENT_ID,
				"component_name": COMPONENT_NAME,
				"studio_app": app.name,
				"block": frappe.as_json(_component_block()),
				"script": script,
			}
		)
		component.insert()
		created = True

	return {
		"app_name": app.name,
		"component_id": COMPONENT_ID,
		"component_name": COMPONENT_NAME,
		"source_stamp": SOURCE_STAMP,
		"created": created,
	}


def preflight_lending_component(app_name: str) -> None:
	"""Check component prerequisites before the draft transaction creates documents."""
	if not isinstance(app_name, str) or not app_name.strip():
		raise ContractError("app_name must be a non-empty Studio App name")
	_preflight_lending_component(app_name.strip(), reject_existing=True)


def _preflight_lending_component(app_name: str, *, reject_existing: bool = False) -> None:
	if not frappe.db.exists("DocType", "Studio Component"):
		raise ContractError("Studio custom components are unavailable on this site")
	meta = frappe.get_meta("Studio Component")
	fields = {field.fieldname for field in meta.fields}
	if not {"component_id", "component_name", "studio_app", "block", "script"} <= fields:
		raise ContractError("Studio Component schema does not match the registered component contract")
	_read_owned_source()
	name = f"{app_name}/{COMPONENT_ID}"
	if reject_existing and frappe.db.exists("Studio Component", name):
		raise ContractError("The Huf lending component already exists for this Studio app")


def _read_owned_source() -> str:
	try:
		source = SOURCE_PATH.read_text(encoding="utf-8")
	except OSError as exc:
		raise ContractError("Huf lending component source is unavailable") from exc
	if not source.startswith(SOURCE_STAMP + "\n"):
		raise ContractError("Huf lending component source stamp is invalid")
	return source


def _component_block() -> dict[str, Any]:
	# Inline forms (legacy action_button blocks) hide whenever a compact mode prop is set.
	from huf.ai.deskai.studio_authoring.blocks._render import mark_containers  # _render imports this module

	inline = "!props.trigger && !props.loan && "
	block = {
		"componentId": "huf-lending-controls-root",
		"componentName": "div",
		"originalElement": "div",
		"baseStyles": {"display": "flex", "flexDirection": "column", "gap": "24px"},
		"children": [
			*_issue_return_forms("", inline, boxed=True),
			{
				"componentId": "lending-controls-status",
				"componentName": "TextBlock",
				"visibilityCondition": f"{{{{ {inline}true }}}}",
				"componentProps": {"text": "{{ statusMessage }}", "tag": "p", "fontSize": "text-p-base"},
			},
			_trigger_block(),
			_row_return_block(),
		],
	}
	return mark_containers([block])[0]


def _issue_return_forms(prefix: str, gate: str, *, boxed: bool) -> list[dict[str, Any]]:
	return [
		_action_form(
			f"{prefix}issue",
			"Issue a book",
			"issue_book",
			[
				_select(f"{prefix}issue-book", "Book", "bookOptions", "selectedBook", "Choose a book"),
				_select(f"{prefix}issue-borrower", "Borrower", "borrowerOptions", "selectedBorrower", "Choose a borrower"),
				_date_input(f"{prefix}issue-issued-on", "Issue date", "issuedOn"),
				_date_input(f"{prefix}issue-due-date", "Due date", "dueDate"),
			],
			"issueBook(selectedBook.value, selectedBorrower.value, issuedOn.value, dueDate.value)",
			gate=gate,
			boxed=boxed,
		),
		_action_form(
			f"{prefix}return",
			"Return a book",
			"return_book",
			[
				_select(f"{prefix}return-loan", "Open loan", "loanOptions", "selectedLoan", "Choose a loan"),
				_date_input(f"{prefix}return-date", "Return date", "returnedOn"),
			],
			"returnBook(selectedLoan.value, returnedOn.value)",
			gate=gate,
			boxed=boxed,
		),
	]


def _trigger_block() -> dict[str, Any]:
	"""A button that opens the lending forms in a floating panel (header and empty-state CTAs)."""
	return {
		"componentId": "lending-trigger",
		"componentName": "div",
		"visibilityCondition": "{{ !props.loan && !!props.trigger }}",
		"baseStyles": {"display": "flex", "flexDirection": "column", "alignItems": "center"},
		"children": [
			{
				"componentId": "lending-trigger-button",
				"componentName": "Button",
				"baseStyles": {"minHeight": "36px", "fontSize": "14px"},
				"mobileStyles": {"minHeight": "44px"},
				"componentProps": {"label": "{{ props.trigger }}", "variant": "{{ props.variant || 'solid' }}"},
				"componentEvents": {"click": {"event": "click", "action": "Run Script", "script": "open.value = !open.value"}},
			},
			{
				"componentId": "lending-scrim",
				"componentName": "div",
				"visibilityCondition": "{{ open }}",
				"baseStyles": {
					"position": "fixed",
					"top": "0px",
					"right": "0px",
					"bottom": "0px",
					"left": "0px",
					"zIndex": "49",
					"backgroundColor": "rgba(0, 0, 0, 0.4)",
				},
				"componentEvents": {"click": {"event": "click", "action": "Run Script", "script": "open.value = false"}},
			},
			{
				"componentId": "lending-panel",
				"componentName": "div",
				"visibilityCondition": "{{ open }}",
				"baseStyles": {
					"position": "fixed",
					"top": "50%",
					"left": "50%",
					"transform": "translate(-50%, -50%)",
					"width": "min(440px, calc(100vw - 24px))",
					"maxHeight": "calc(100vh - 48px)",
					"overflowY": "auto",
					"zIndex": "50",
					"display": "flex",
					"flexDirection": "column",
					"gap": "16px",
					"padding": "20px",
					"backgroundColor": "var(--surface-base)",
					"border": "1px solid var(--outline-gray-2)",
					"borderRadius": "16px",
					"boxShadow": "0px 8px 24px rgba(0, 0, 0, 0.12)",
					"textAlign": "left",
				},
				# Below 768px the dialog becomes a full-width bottom sheet.
				"tabletStyles": {
					"top": "auto",
					"bottom": "0px",
					"left": "0px",
					"transform": "none",
					"width": "100%",
					"maxHeight": "85vh",
					"padding": "16px 16px 24px",
					"borderRadius": "16px 16px 0px 0px",
				},
				"children": [
					*_issue_return_forms("pop-", "", boxed=False),
					{
						"componentId": "lending-pop-status",
						"componentName": "TextBlock",
						"componentProps": {"text": "{{ statusMessage }}", "tag": "p", "fontSize": "text-p-base"},
					},
					{
						"componentId": "lending-pop-close",
						"componentName": "Button",
						"componentProps": {"label": "Close", "variant": "ghost"},
						"componentEvents": {"click": {"event": "click", "action": "Run Script", "script": "open.value = false"}},
					},
				],
			},
		],
	}


def _row_return_block() -> dict[str, Any]:
	"""A compact Return button for one loan row; the page passes the row's loan name."""
	return {
		"componentId": "lending-row-return",
		"componentName": "div",
		"visibilityCondition": "{{ !!props.loan }}",
		"baseStyles": {"display": "flex", "flexDirection": "column", "alignItems": "flex-end", "gap": "4px"},
		"children": [
			{
				"componentId": "lending-row-return-button",
				"componentName": "Button",
				"baseStyles": {"minHeight": "32px", "fontSize": "14px"},
				"mobileStyles": {"minHeight": "44px"},
				"componentProps": {"label": "Return", "variant": "subtle", "size": "md"},
				"componentEvents": {"click": {"event": "click", "action": "Run Script", "script": "returnBook(rowLoan, null)"}},
			},
			{
				"componentId": "lending-row-status",
				"componentName": "TextBlock",
				"componentProps": {"text": "{{ statusMessage }}", "tag": "p", "fontSize": "text-xs"},
			},
		],
	}


def _action_form(
	form_id: str,
	title: str,
	action: str,
	fields: list[dict[str, Any]],
	script: str,
	*,
	gate: str = "",
	boxed: bool = True,
) -> dict[str, Any]:
	box = {"padding": "20px", "border": "1px solid var(--outline-gray-2)", "borderRadius": "8px"} if boxed else {}
	return {
		"componentId": f"lending-{form_id}-form",
		"componentName": "div",
		"visibilityCondition": f"{{{{ {gate}props.actions.includes('{action}') }}}}",
		"baseStyles": {
			"display": "flex",
			"flexDirection": "column",
			"gap": "12px",
			**box,
		},
		"children": [
			{
				"componentId": f"lending-{form_id}-heading",
				"componentName": "TextBlock",
				"componentProps": {"text": title, "tag": "h2", "fontSize": "text-xl"},
			},
			*fields,
			{
				"componentId": f"lending-{form_id}-submit",
				"componentName": "Button",
				"componentProps": {"label": title, "variant": "solid"},
				"componentEvents": {"click": {"event": "click", "action": "Run Script", "script": script}},
			},
		],
	}


def _select(block_id: str, label: str, options: str, variable: str, placeholder: str) -> dict[str, Any]:
	return {
		"componentId": f"lending-{block_id}",
		"componentName": "Select",
		"baseStyles": {"fontSize": "14px"},
		"componentProps": {
			"label": label,
			"placeholder": placeholder,
			"options": f"{{{{ {options} }}}}",
			"modelValue": {"$type": "variable", "name": variable},
		},
	}


def _date_input(block_id: str, label: str, variable: str) -> dict[str, Any]:
	return {
		"componentId": f"lending-{block_id}",
		"componentName": "TextInput",
		"baseStyles": {"fontSize": "14px"},
		"componentProps": {
			"label": label,
			"type": "text",
			"placeholder": "{{ dateHint }}",
			"modelValue": {"$type": "variable", "name": variable},
		},
	}
