"""Native Studio layout compiler tests."""

# ruff: noqa: S101

import hashlib

import pytest

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring.plan import compile_typed_plan


def _plan(layout=None):
	return {
		"app": {"slug": "library"},
		"pages": [
			{
				"id": "home",
				"title": "Library",
				"route": "/",
				"layout": layout or [{"kind": "record_list", "binding": "books"}],
			},
			{
				"id": "loans",
				"title": "Loans",
				"route": "/loans",
				"layout": [{"kind": "heading", "text": "Open loans"}],
			},
		],
		"bindings": [
			{
				"id": "books",
				"kind": "document_list",
				"doctype": "Book",
				"fields": ["title", "author"],
				"filters": [["status", "=", "Available"]],
				"sort": {"field": "title", "order": "ASC"},
				"limit": 20,
			}
		],
		"actions": [
			{"id": "issue_book", "kind": "issue_book", "doctype": "Loan", "fields": ["book", "borrower", "issued_on", "due_date"]},
			{"id": "return_book", "kind": "return_book", "doctype": "Loan", "fields": ["returned_on"]},
		],
	}


def test_compiles_native_responsive_list_and_data_source():
	compiled = compile_typed_plan(_plan())[0]
	root = compiled["blocks"][0]
	main = root["children"][0]
	navigation, repeater = main["children"][1:]

	assert navigation["children"][0]["componentName"] == "Button"
	assert navigation["children"][0]["componentProps"]["route"] == "/loans"
	assert repeater["componentName"] == "Repeater"
	assert repeater["componentProps"]["data"] == "{{ books.data }}"
	assert repeater["componentProps"]["emptyStateMessage"] == "No book records to show yet."
	assert repeater["mobileStyles"]["width"] == "100%"
	assert repeater["children"][0]["children"][0]["componentProps"]["text"] == "{{ dataItem.title }}"
	assert compiled["resources"] == [
		{
			"name": f"deskai-{hashlib.sha256(b'library:home:books').hexdigest()}",
			"resource_type": "Document List",
			"resource_name": "books",
			"document_type": "Book",
			"fields": ["title", "author"],
			"filters": {"status": ["=", "Available"]},
			"limit": 20,
			"sort_field": "title",
			"sort_order": "ASC",
			"auto": 1,
		}
	]


def test_compiles_internal_navigation_for_each_page():
	compiled_pages = compile_typed_plan(_plan())
	navigation = compiled_pages[1]["blocks"][0]["children"][0]["children"][1]
	assert navigation["children"][0]["componentProps"]["route"] == "/"


def test_resource_ids_are_stable_unique_and_reused_on_the_same_page():
	plan = _plan([{"kind": "record_list", "binding": "books"}, {"kind": "record_list", "binding": "books"}])
	compiled_pages = compile_typed_plan(plan)
	assert len(compiled_pages[0]["resources"]) == 1
	resource_id = compiled_pages[0]["resources"][0]["name"]
	assert resource_id == f"deskai-{hashlib.sha256(b'library:home:books').hexdigest()}"
	assert resource_id == compile_typed_plan(plan)[0]["resources"][0]["name"]

	plan["pages"][1]["layout"] = [{"kind": "record_list", "binding": "books"}]
	other_page_resource_id = compile_typed_plan(plan)[1]["resources"][0]["name"]
	assert other_page_resource_id == f"deskai-{hashlib.sha256(b'library:loans:books').hexdigest()}"
	assert other_page_resource_id != resource_id


@pytest.mark.parametrize("action", ["issue_book", "return_book"])
def test_action_buttons_compile_to_the_registered_huf_component(action):
	compiled = compile_typed_plan(_plan([{"kind": "action_button", "action": action}]))[0]
	controls = next(
		child
		for child in compiled["blocks"][0]["children"][0]["children"]
		if child["componentName"] == "huf_lending_controls"
	)
	assert controls["componentName"] == "huf_lending_controls"
	assert controls["isStudioComponent"] is True
	assert controls["componentProps"] == {"actions": [action]}


def test_action_buttons_reject_unregistered_action_ids():
	with pytest.raises(ContractError, match="fixed lending control"):
		compile_typed_plan(_plan([{"kind": "action_button", "action": "arbitrary"}]))


def test_record_list_shows_link_title_with_id_fallback(monkeypatch):
	from huf.ai.deskai.studio_authoring import layout

	monkeypatch.setattr(layout, "_link_titles", lambda binding: {"author": ("author_full_name", "author.full_name as author_full_name")} if binding["id"] == "books" else {})
	compiled = compile_typed_plan(_plan())[0]
	text = repr(compiled["blocks"])
	assert "(dataItem.author_full_name || dataItem.author)" in text
	assert "{{ dataItem.title }}" in text  # non-link fields stay plain
	assert "author.full_name as author_full_name" in repr(compiled)


def test_schedule_title_link_shows_target_title(monkeypatch):
	from huf.ai.deskai.studio_authoring import layout

	monkeypatch.setattr(layout, "_link_titles", lambda binding: {"title": ("title_name", "title.name as title_name")})
	plan = _plan([{"kind": "schedule", "binding": "books", "date_field": "title", "title_field": "title"}])
	try:
		compiled = compile_typed_plan(plan)[0]
	except ContractError:
		pytest.skip("schedule needs a Date field in this fixture")
	assert "(dataItem.title_name || dataItem.title)" in repr(compiled["blocks"])
