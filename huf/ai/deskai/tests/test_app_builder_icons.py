"""Icons for generated apps: validation, keyword fallback and what the build writes."""

# ruff: noqa: S101

import pytest

from huf.ai.deskai.app_builder import apply, icons, schema, shell_icons
from huf.ai.deskai.contracts import SchemaError


def bp(**extra):
	field = {"label": "Name", "fieldname": "name1", "fieldtype": "Data"}
	return {
		"title": "Library Lending",
		"role": "R",
		"doctypes": [{"name": "Book Loan", "fields": [field]}, {"name": "Borrower", "fields": [field]}],
		"reports": [{"name": "Loans Due", "doctype": "Book Loan", "columns": ["name1"], "filters": []}],
		**extra,
	}


def test_valid_set_comes_from_the_sprite():
	assert {"book-open", "wrench", "receipt", "calendar-check"} <= icons.valid_icons()
	assert not icons.is_valid("folder-xyz") and not icons.is_valid(None)


@pytest.mark.parametrize(
	("text", "icon"),
	[
		("Library Lending", "book-open"),
		("Equipment Catalog", "wrench"),
		("Expense Approvals", "receipt"),
		("Facilities Maintenance", "calendar-check"),
		("Zzz Qqq", icons.DEFAULT_ICON),
	],
)
def test_keyword_fallback_is_always_a_valid_icon(text, icon):
	picked = icons.pick_icon(None, text)
	assert picked == icon and icons.is_valid(picked)


def test_invalid_declared_icon_falls_back():
	assert icons.pick_icon("not-an-icon", "Expense Claim") == "receipt"
	assert icons.pick_icon("wrench", "Expense Claim") == "wrench"


def test_schema_accepts_valid_and_rejects_unknown_icons():
	schema.check_blueprint(bp(icon="book-open"))
	with pytest.raises(SchemaError) as err:
		schema.check_blueprint(bp(icon="book-opn"))
	assert "icon" in str(err.value)
	spec = bp()
	spec["doctypes"][0]["icon"] = "nope-icon"
	with pytest.raises(SchemaError):
		schema.check_blueprint(spec)


def test_published_schema_declares_icon():
	props = schema.blueprint_schema()["properties"]
	assert "icon" in props and "icon" in props["doctypes"]["items"]["properties"]


def test_workspace_values_carry_icon_and_color():
	values = apply._workspace_values(bp(), None)
	assert values["icon"] == "book-open" and values["indicator_color"] == icons.COLOR
	assert apply._workspace_values(bp(icon="wrench"), None)["icon"] == "wrench"


def test_sidebar_items_all_have_valid_icons():
	items = shell_icons.sidebar_items(bp())
	assert [i["label"] for i in items] == ["Home", "Book loans", "Borrowers", "Loans due"]
	assert all(icons.is_valid(i["icon"]) for i in items)
	assert items[1]["icon"] == "book-open" and items[2]["icon"] == "users" and items[3]["icon"] == icons.REPORT_ICON


def test_build_writes_sidebar_and_desktop_icon():
	import frappe

	spec = bp(title="Zzz Qqq Desk", reports=[])
	spec["doctypes"] = [{"name": "ToDo", "fields": []}, {"name": "Note", "fields": []}]
	try:
		frappe.get_doc({"doctype": "Module Def", "module_name": spec["title"], "custom": 1}).insert()
		shell_icons.save_sidebar(spec)
		rows = frappe.get_doc("Sidebar", spec["title"])
		assert rows.header_icon == icons.DEFAULT_ICON and rows.module == spec["title"]
		assert all(icons.is_valid(i.icon) for i in rows.items) and len(rows.items) == 3
		shell_icons.save_desktop_icon(spec)  # only writes on icon-grid sites; must not raise elsewhere
		if frappe.db.exists("Desktop Icon", spec["title"]):
			assert frappe.db.get_value("Desktop Icon", spec["title"], ["icon", "bg_color"]) == (icons.DEFAULT_ICON, icons.COLOR)
	finally:
		frappe.db.rollback()
