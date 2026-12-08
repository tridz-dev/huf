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
	return {
		"componentId": "huf-lending-controls-root",
		"componentName": "div",
		"originalElement": "div",
		"baseStyles": {"display": "flex", "flexDirection": "column", "gap": "24px"},
		"children": [
			_action_form(
				"issue",
				"Issue a book",
				"issue_book",
				[
					_select("issue-book", "Book", "bookOptions", "selectedBook"),
					_select("issue-borrower", "Borrower", "borrowerOptions", "selectedBorrower"),
					_date_input("issue-issued-on", "Issue date", "issuedOn"),
					_date_input("issue-due-date", "Due date", "dueDate"),
				],
				"issueBook(selectedBook.value, selectedBorrower.value, issuedOn.value, dueDate.value)",
			),
			_action_form(
				"return",
				"Return a book",
				"return_book",
				[
					_select("return-loan", "Open loan", "loanOptions", "selectedLoan"),
					_date_input("return-date", "Return date", "returnedOn"),
				],
				"returnBook(selectedLoan.value, returnedOn.value)",
			),
			{
				"componentId": "lending-controls-status",
				"componentName": "TextBlock",
				"componentProps": {"text": "{{ statusMessage }}", "tag": "p", "fontSize": "text-p-base"},
			},
		],
	}


def _action_form(
	form_id: str,
	title: str,
	action: str,
	fields: list[dict[str, Any]],
	script: str,
) -> dict[str, Any]:
	return {
		"componentId": f"lending-{form_id}-form",
		"componentName": "div",
		"visibilityCondition": f"{{{{ props.actions.includes('{action}') }}}}",
		"baseStyles": {
			"display": "flex",
			"flexDirection": "column",
			"gap": "12px",
			"padding": "20px",
			"border": "1px solid var(--outline-gray-2)",
			"borderRadius": "8px",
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


def _select(block_id: str, label: str, options: str, variable: str) -> dict[str, Any]:
	return {
		"componentId": f"lending-{block_id}",
		"componentName": "Select",
		"componentProps": {
			"label": label,
			"options": f"{{{{ {options} }}}}",
			"modelValue": {"$type": "variable", "name": variable},
		},
	}


def _date_input(block_id: str, label: str, variable: str) -> dict[str, Any]:
	return {
		"componentId": f"lending-{block_id}",
		"componentName": "TextInput",
		"componentProps": {
			"label": label,
			"type": "date",
			"modelValue": {"$type": "variable", "name": variable},
		},
	}
