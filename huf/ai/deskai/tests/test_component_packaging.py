"""Focused checks for the fixed private Studio component package."""

# ruff: noqa: S101

import inspect
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring import component_packaging as packaging


def test_package_inserts_only_the_stamped_component(monkeypatch):
	inserted = []
	app = SimpleNamespace(name="library", is_standard=0, check_permission=Mock())

	class Component:
		def __init__(self, data):
			self.__dict__.update(data)
			self.insert = Mock(side_effect=lambda: inserted.append(self))

	fake_frappe = SimpleNamespace(
		get_doc=Mock(side_effect=lambda doctype, *args: app if doctype == "Studio App" else Component(doctype)),
		db=SimpleNamespace(exists=Mock(side_effect=lambda doctype, name=None: doctype == "DocType" and name == "Studio Component")),
		get_meta=Mock(return_value=SimpleNamespace(fields=[SimpleNamespace(fieldname=name) for name in {"component_id", "component_name", "studio_app", "block", "script"}])),
		as_json=Mock(side_effect=lambda value: value),
	)
	monkeypatch.setattr(packaging, "frappe", fake_frappe)

	result = packaging.package_lending_component(" library ")

	assert result == {
		"app_name": "library",
		"component_id": "huf_lending_controls",
		"component_name": "Huf Lending Controls",
		"source_stamp": packaging.SOURCE_STAMP,
		"created": True,
	}
	assert len(inserted) == 1
	component = inserted[0]
	assert component.studio_app == "library"
	assert component.component_id == packaging.COMPONENT_ID
	assert component.script.startswith(packaging.SOURCE_STAMP)
	assert packaging.SOURCE_PATH.read_text(encoding="utf-8") == component.script
	component_nodes = _component_nodes(component.block)
	assert {node.get("componentId") for node in component_nodes} >= {
		"lending-issue-form",
		"lending-issue-book",
		"lending-issue-borrower",
		"lending-issue-submit",
		"lending-return-form",
		"lending-return-loan",
		"lending-return-submit",
	}
	assert "props.actions.includes('issue_book')" in str(component.block)
	assert "props.actions.includes('return_book')" in str(component.block)
	selects = {node["componentId"]: node for node in component_nodes if node.get("componentName") == "Select"}
	assert selects["lending-issue-book"]["componentProps"]["options"] == "{{ bookOptions }}"
	assert selects["lending-issue-book"]["componentProps"]["modelValue"] == {
		"$type": "variable",
		"name": "selectedBook",
	}
	date_inputs = [node for node in component_nodes if node.get("componentName") == "TextInput"]
	assert date_inputs and all(node["componentProps"]["type"] == "text" and node["componentProps"]["placeholder"] == "{{ dateHint }}" for node in date_inputs)
	buttons = {node["componentId"]: node for node in component_nodes if node.get("componentName") == "Button"}
	assert buttons["lending-issue-submit"]["componentEvents"]["click"]["action"] == "Run Script"
	assert buttons["lending-return-submit"]["componentEvents"]["click"]["action"] == "Run Script"
	assert "huf.ai.deskai.studio_authoring.lending.issue_book" in component.script
	assert "huf.ai.deskai.studio_authoring.lending.return_book" in component.script
	assert "frappe.client.get_list" in component.script
	assert 'import { computed, ref } from "vue"' in component.script
	assert buttons["lending-issue-submit"]["componentEvents"]["click"]["script"] == (
		"issueBook(selectedBook.value, selectedBorrower.value, issuedOn.value, dueDate.value)"
	)
	assert buttons["lending-return-submit"]["componentEvents"]["click"]["script"] == (
		"returnBook(selectedLoan.value, returnedOn.value)"
	)
	app.check_permission.assert_called_once_with("write")


def _component_nodes(block):
	if isinstance(block, str):
		block = json.loads(block)
	return [block] + [
		node
		for child in block.get("children", [])
		for node in _component_nodes(child)
	]


def test_package_repairs_the_block_of_an_existing_stamped_component(monkeypatch):
	app = SimpleNamespace(name="library", is_standard=0, check_permission=Mock())
	component = SimpleNamespace(
		component_id=packaging.COMPONENT_ID,
		studio_app="library",
		script=packaging.SOURCE_STAMP + "\nold script",
		block=json.dumps({"componentName": "div", "children": []}),
		check_permission=Mock(),
		save=Mock(),
	)
	fake_frappe = SimpleNamespace(
		get_doc=Mock(side_effect=[app, component]),
		db=SimpleNamespace(
			exists=Mock(
				side_effect=lambda doctype, name=None: (doctype == "DocType" and name == "Studio Component")
				or name == "library/huf_lending_controls"
			)
		),
		get_meta=Mock(
			return_value=SimpleNamespace(
				fields=[
					SimpleNamespace(fieldname=name)
					for name in {"component_id", "component_name", "studio_app", "block", "script"}
				]
			)
		),
		as_json=Mock(side_effect=lambda value: json.dumps(value)),
	)
	monkeypatch.setattr(packaging, "frappe", fake_frappe)

	result = packaging.package_lending_component("library")

	assert result["created"] is False
	component_ids = {node.get("componentId") for node in _component_nodes(component.block)}
	assert "lending-issue-submit" in component_ids
	assert "lending-return-submit" in component_ids
	component.check_permission.assert_called_once_with("write")
	component.save.assert_called_once()


def test_package_does_not_accept_proposal_code_or_rpc_method():
	assert list(inspect.signature(packaging.package_lending_component).parameters) == ["app_name"]


def test_package_refuses_exported_standard_apps(monkeypatch):
	app = SimpleNamespace(name="library", is_standard=1, check_permission=Mock())
	monkeypatch.setattr(packaging, "frappe", SimpleNamespace(get_doc=Mock(return_value=app)))

	with pytest.raises(ContractError, match="private database-backed"):
		packaging.package_lending_component("library")

	app.check_permission.assert_called_once_with("write")


def test_package_does_not_overwrite_unstamped_component(monkeypatch):
	app = SimpleNamespace(name="library", is_standard=0, check_permission=Mock())
	component = SimpleNamespace(
		component_id=packaging.COMPONENT_ID,
		studio_app="library",
		script="export default { setup() { return {} } }",
		check_permission=Mock(),
		save=Mock(),
	)
	fake_frappe = SimpleNamespace(
		get_doc=Mock(side_effect=[app, component]),
		db=SimpleNamespace(exists=Mock(side_effect=lambda doctype, name=None: (doctype == "DocType" and name == "Studio Component") or name == "library/huf_lending_controls")),
		get_meta=Mock(return_value=SimpleNamespace(fields=[SimpleNamespace(fieldname=name) for name in {"component_id", "component_name", "studio_app", "block", "script"}])),
	)
	monkeypatch.setattr(packaging, "frappe", fake_frappe)

	with pytest.raises(ContractError, match="not stamped as Huf-owned"):
		packaging.package_lending_component("library")

	component.save.assert_not_called()
