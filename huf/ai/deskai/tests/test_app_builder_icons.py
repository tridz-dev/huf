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
	assert values["icon"] == icons.app_icon(bp()) and icons.is_valid(values["icon"]) and values["indicator_color"] == icons.COLOR
	assert apply._workspace_values(bp(icon="wrench"), None)["icon"] == "wrench"


def test_sidebar_items_all_have_valid_icons():
	items = shell_icons.sidebar_items(bp())
	assert [i["label"] for i in items] == ["Home", "Book loans", "Borrowers", "Loans due"]
	assert all(icons.is_valid(i["icon"]) for i in items)
	assert items[1]["icon"] == "arrow-left-right" and items[2]["icon"] == "users" and items[3]["icon"] == "calendar-days"


def test_build_writes_sidebar_and_desktop_icon():
	import frappe

	spec = bp(title="Zzz Qqq Desk", reports=[])
	spec["doctypes"] = [{"name": "ToDo", "fields": []}, {"name": "Note", "fields": []}]
	try:
		frappe.get_doc({"doctype": "Module Def", "module_name": spec["title"], "custom": 1}).insert()
		shell_icons.save_sidebar(spec)
		rows = frappe.get_doc("Sidebar", spec["title"])
		assert rows.header_icon == "layout-dashboard" and rows.module == spec["title"]
		assert all(icons.is_valid(i.icon) for i in rows.items) and len(rows.items) == 3
		shell_icons.save_desktop_icon(spec)  # only writes on icon-grid sites; must not raise elsewhere
		if frappe.db.exists("Desktop Icon", spec["title"]):
			assert frappe.db.get_value("Desktop Icon", spec["title"], ["icon", "bg_color"]) == ("layout-dashboard", icons.COLOR)
	finally:
		frappe.db.rollback()


def _case(title, doctypes, reports, **extra):
	field = {"label": "Name", "fieldname": "name1", "fieldtype": "Data"}
	return {
		"title": title,
		"role": "R",
		"doctypes": [{"name": n, "fields": [field], **({"icon": i} if i else {})} for n, i in doctypes],
		"reports": [{"name": n, "doctype": doctypes[0][0], "columns": ["name1"], "filters": []} for n in reports],
		**extra,
	}


def _sidebar(spec):
	items = shell_icons.sidebar_items(spec)
	return [(i["label"], i["icon"]) for i in items], icons.app_icon(spec)


def _assert_distinct(spec):
	rows, header = _sidebar(spec)
	picked = [icon for _, icon in rows] + [header]
	assert len(set(picked)) == len(picked), (rows, header)
	assert all(icons.is_valid(i) for i in picked)
	return dict(rows), header


def test_live_library_case_has_seven_distinct_icons():
	spec = _case(
		"Library Lending",
		[("Library Book", None), ("Book Loan", None)],
		["Overdue Loans", "Loans Due This Week", "Active Book Loans"],
	)
	rows, header = _assert_distinct(spec)
	assert len(rows) + 1 == 7
	assert rows["Library books"] == "book-open" and rows["Book loans"] in ("arrow-left-right", "hand-coins")
	assert rows["Overdue loans"] in ("alarm-clock", "triangle-alert")
	assert rows["Loans due this week"] == "calendar-days" and rows["Active book loans"] == "list-checks"


def test_role_nouns_beat_domain_noun():
	spec = _case("Lending Desk", [("Borrower", None), ("Book Loan", None), ("Book", None)], [])
	rows, _ = _assert_distinct(spec)
	assert rows["Borrowers"] == "users" and rows["Book loans"] == "arrow-left-right" and rows["Books"] == "book-open"


def test_expense_case():
	spec = _case(
		"Expense Desk",
		[("Expense Claim", None), ("Expense Category", None)],
		["Pending Approvals", "Claims By Status", "Returned Claims History"],
	)
	rows, _ = _assert_distinct(spec)
	assert rows["Expense claims"] == "receipt" and rows["Expense categories"] == "tags"
	assert rows["Pending approvals"] in ("hourglass", "clipboard-check") and rows["Claims by status"] == "chart-pie"
	assert rows["Returned claims history"] == "history"


def test_maintenance_case():
	spec = _case(
		"Facilities Maintenance",
		[("Asset", None), ("Location", None), ("Maintenance Visit", None)],
		["Overdue Visits", "Open Visits", "Visit Totals"],
	)
	rows, _ = _assert_distinct(spec)
	assert rows["Assets"] == "package" and rows["Locations"] == "map-pin" and rows["Maintenance visits"] == "calendar-check"
	assert rows["Overdue visits"] in ("alarm-clock", "triangle-alert") and rows["Open visits"] == "list-checks"


def test_collision_falls_back_to_next_candidate_and_pool():
	spec = _case("Zzz Qqq", [("Loan A", None), ("Loan B", None), ("Loan C", None), ("Loan D", None)], ["Plain One", "Plain Two", "Plain Three"])
	rows, _ = _assert_distinct(spec)
	assert rows["Loan as"] == "arrow-left-right" and rows["Loan bs"] == "hand-coins"
	assert rows["Loan cs"] not in ("book-open",) and rows["Loan cs"] in icons.GENERIC_POOL + (icons.RECORD_ICON,)
	assert rows["Plain one"] == "chart-column" and rows["Plain two"] == "chart-bar" and rows["Plain three"] == "chart-line"


def test_assign_unique_icons_keeps_explicit_and_moves_later_duplicate():
	rows = [
		{"kind": "doctype", "name": "Alpha", "icon": "wrench"},
		{"kind": "doctype", "name": "Beta", "icon": "wrench"},
		{"kind": "doctype", "name": "Gamma", "icon": "not-an-icon"},
		{"kind": "report", "name": "Overdue", "icon": None},
		{"kind": "header", "name": "Zzz", "icon": "house"},
		{"kind": "home", "name": "Home"},
	]
	picked = icons.assign_unique_icons(rows)
	assert picked[0] == "wrench" and picked[1] != "wrench" and picked[4] == "house"
	assert len(set(picked)) == len(picked) and picked[5] != "house" and picked[3] == "alarm-clock"


def test_every_candidate_name_is_in_the_sprite():
	names = {icon for _, c in icons.ROLE_ICONS for icon in c} | {icon for _, c in icons.REPORT_INTENTS for icon in c}
	names |= set(icons.GENERIC_POOL) | set(icons.HEADER_POOL) | set(icons.CHART_FALLBACKS) | set(icons.HOME_CANDIDATES)
	assert names <= icons.valid_icons(), sorted(names - icons.valid_icons())


def test_validation_replaces_repeated_explicit_icons_and_notes_them(monkeypatch):
	from huf.ai.deskai.app_builder import api

	spec = _case("Zzz Desk", [("Alpha", "wrench"), ("Beta", "wrench")], [], icon="wrench")
	reviewed = {"title": spec["title"], "doctypes": [dict(d) for d in spec["doctypes"]], "icon": "wrench"}
	icons.dedupe_explicit(reviewed)
	picked = [reviewed["icon"], *(d["icon"] for d in reviewed["doctypes"])]
	assert picked[0] == "wrench" and len(set(picked)) == 3
	notes = api._review_notes({"title": "Zzz Desk", **reviewed}, spec)
	assert len(notes) == 2 and all("already used" in n for n in notes)
