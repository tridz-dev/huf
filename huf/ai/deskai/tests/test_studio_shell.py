"""Typed shell, page header, stat strip and data table tests for Studio plan v2."""

# ruff: noqa: S101

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring import component_packaging, drafts, validator
from huf.ai.deskai.studio_authoring.plan import compile_typed_plan, validate_plan

SAMPLE = Path("/home/ubuntu/Code/Huf/workspace/deskai-evidence/worldef-sprint/studio-sample-plan.json")

TYPES = {
	"Book": {"title": "Data", "author": "Data", "accession_number": "Data", "active": "Check"},
	"Borrower": {"full_name": "Data", "contact": "Data"},
	"Loan": {"book": "Link", "borrower": "Link", "issued_on": "Date", "due_date": "Date", "returned_on": "Date", "status": "Select"},
}


def _plan():
	return {
		"version": 2,
		"app": {"title": "Library", "slug": "library", "show_on_desktop": True, "navigation": "sidebar"},
		"pages": [
			{"id": "today", "title": "Today", "route": "/", "guest_access": False, "layout": [
				{"kind": "page_header", "title": "Today", "subtitle": "Loans", "primary_action": {"action": "issue_book"}},
				{"kind": "stat_cards", "cards": [{"label": "On loan", "binding": "open_loans", "tone": "blue"}, {"label": "Books", "binding": "books"}]},
				{"kind": "data_table", "binding": "open_loans", "title": "On loan", "columns": [
					{"field": "book", "label": "Book"},
					{"field": "due_date", "label": "Due", "kind": "date"},
					{"field": "status", "label": "Status", "kind": "badge"},
				], "row_action": "return_book", "empty": {"title": "Nothing on loan", "cta": "issue_book"}},
			]},
			{"id": "catalog", "title": "Catalog", "route": "/catalog", "guest_access": False, "layout": [
				{"kind": "data_table", "binding": "books", "columns": [{"field": "title", "label": "Title", "kind": "link", "route": "/"}]},
			]},
		],
		"bindings": [
			{"id": "open_loans", "kind": "document_list", "doctype": "Loan", "fields": ["book", "due_date", "status"], "filters": [["status", "=", "On Loan"]], "sort": {"field": "due_date", "order": "ASC"}, "limit": 20},
			{"id": "books", "kind": "document_list", "doctype": "Book", "fields": ["title", "author"], "filters": [["active", "=", 1]], "sort": {"field": "title", "order": "ASC"}, "limit": 20},
		],
		"actions": [
			{"id": "issue_book", "kind": "issue_book", "doctype": "Loan", "fields": ["book", "borrower", "issued_on", "due_date"]},
			{"id": "return_book", "kind": "return_book", "doctype": "Loan", "fields": ["returned_on"]},
		],
	}


@pytest.fixture(autouse=True)
def typed_frappe(monkeypatch):
	fake = SimpleNamespace(
		db=SimpleNamespace(exists=lambda doctype, name=None: name in TYPES),
		has_permission=lambda doctype, permission: True,
		get_meta=lambda doctype: SimpleNamespace(fields=[SimpleNamespace(fieldname=n, fieldtype=t) for n, t in TYPES[doctype].items()]),
	)
	monkeypatch.setattr(validator, "frappe", fake)
	monkeypatch.setattr(validator, "_permitted_fields", lambda doctype: set(TYPES[doctype]))


def _walk(block):
	yield block
	for child in block.get("children", []):
		yield from _walk(child)


def _compile(plan, index=0):
	return compile_typed_plan(validate_plan(plan))[index]


def _nodes(compiled):
	return list(_walk(compiled["blocks"][0]))


def _by_id(compiled):
	return {node["componentId"]: node for node in _nodes(compiled)}


# ---- validation ----

def test_accepts_full_plan_and_normalizes_new_blocks():
	result = validate_plan(_plan())
	assert result["app"]["navigation"] == "sidebar"
	header, stats, table = result["pages"][0]["layout"]
	assert header["primary_action"] == {"action": "issue_book"}
	assert stats["cards"][1] == {"label": "Books", "binding": "books", "tone": "gray"}
	assert table["columns"][1]["kind"] == "date"
	assert table["row_action"] == "return_book"


def test_sample_plan_passes_the_validator():
	assert validate_plan(json.loads(SAMPLE.read_text()))["app"]["navigation"] == "sidebar"


@pytest.mark.parametrize("mutate, message", [
	(lambda p: p["app"].update(navigation="rail"), "app.navigation: got 'rail'; allowed: header, sidebar"),
	(lambda p: p["pages"][0]["layout"][0].update(script="x"), "layout\\[0\\]: unknown key 'script'; allowed: kind, title"),
	(lambda p: p["pages"][0]["layout"].insert(1, {"kind": "page_header", "title": "Two"}), "at most one page header"),
	(lambda p: p["pages"][0]["layout"].insert(0, {"kind": "heading", "text": "First"}), "must be the first block"),
	(lambda p: p["pages"][0]["layout"].append({"kind": "action_button", "action": "issue_book"}), "only one primary action"),
	(lambda p: p["pages"][0]["layout"][0].update(primary_action={"action": "nope"}), "unknown typed action"),
	(lambda p: p["pages"][0]["layout"][0].update(primary_action={"route": "/missing", "label": "Go"}), "must point at a page"),
	(lambda p: p["pages"][0]["layout"][1]["cards"][0].update(tone="purple"), "cards\\[0\\].tone: got 'purple'; allowed"),
	(lambda p: p["pages"][0]["layout"][1]["cards"][0].update(binding="ghost"), "unknown data source"),
	(lambda p: p["pages"][0]["layout"][1].update(cards=[{"label": str(i), "binding": "books"} for i in range(5)]), "cards: has 5 item.*needs 1 to 4"),
	(lambda p: p["pages"][0]["layout"][1].update(cards=[]), "cards: has 0 item.*needs 1 to 4"),
	(lambda p: p["pages"][0]["layout"][2]["columns"].append({"field": "secret", "label": "Secret"}), "fields of the table"),
	(lambda p: p["pages"][0]["layout"][2].update(columns=[]), "columns: has 0 item.*needs 1 to 6"),
	(lambda p: p["pages"][0]["layout"][2]["columns"][0].update(kind="html"), "columns\\[0\\].kind: got 'html'; allowed: badge, date, link, text"),
	(lambda p: p["pages"][0]["layout"][2]["columns"][0].update(kind="date"), "Date or Datetime"),
	(lambda p: p["pages"][0]["layout"][2]["columns"][0].update(kind="link"), "route of a page"),
	(lambda p: p["pages"][0]["layout"][2]["columns"][0].update(route="/"), "Only link columns"),
	(lambda p: p["pages"][0]["layout"][2].update(row_action="issue_book"), "return_book"),
	(lambda p: p["pages"][1]["layout"][0].update(row_action="return_book"), "act on the table"),
	(lambda p: p["pages"][0]["layout"][2]["empty"].update(cta="nope"), "unknown typed action"),
	(lambda p: p["pages"][0]["layout"][2]["empty"].update(extra="x"), "empty: unknown key 'extra'; allowed: title, caption, cta"),
	(lambda p: p["pages"][0].update(guest_access=True), "Guest pages"),
])
def test_rejects_invalid_shell_blocks(mutate, message):
	plan = _plan()
	mutate(plan)
	with pytest.raises(ContractError, match=message):
		validate_plan(plan)


def test_plan_without_navigation_normalizes_exactly_as_before():
	plan = _plan()
	del plan["app"]["navigation"]
	assert "navigation" not in validate_plan(plan)["app"]


# ---- compiled structure ----

def test_header_has_one_solid_primary_and_title():
	compiled = _compile(_plan())
	nodes = _by_id(compiled)
	assert nodes["page-header-title"]["componentProps"]["tag"] == "h1"
	primary = nodes["page-header-primary"]
	assert primary["componentName"] == "huf_lending_controls"
	assert primary["componentProps"] == {"actions": ["issue_book"], "trigger": "Issue a book", "variant": "solid"}
	assert "page-heading" not in nodes
	solid = [n for n in _nodes(compiled) if n.get("componentProps", {}).get("variant") == "solid"]
	assert [n["componentId"] for n in solid] == ["page-header-primary"]  # empty-state CTA steps down


def test_empty_state_cta_is_solid_without_a_header_primary():
	plan = _plan()
	del plan["pages"][0]["layout"][0]["primary_action"]
	nodes = _by_id(_compile(plan))
	assert nodes["empty-3-cta"]["componentProps"]["variant"] == "solid"


def test_route_primary_is_a_solid_link_button():
	plan = _plan()
	plan["pages"][0]["layout"][0]["primary_action"] = {"route": "/catalog", "label": "Browse"}
	primary = _by_id(_compile(plan))["page-header-primary"]
	assert primary["componentName"] == "Button"
	assert primary["componentProps"] == {"label": "Browse", "route": "/catalog", "variant": "solid"}


def test_stat_cards_use_native_server_counts():
	compiled = _compile(_plan())
	nodes = _by_id(compiled)
	assert nodes["stat-2-1-value"]["componentProps"]["text"] == "{{ String(open_loans_count.data ?? '-') }}"
	assert nodes["stat-2-1-value"]["baseStyles"]["color"] == "var(--ink-gray-9)"
	counts = {r["resource_name"]: r for r in compiled["resources"] if r["resource_type"] == "API Resource" and r["resource_name"] != "app_access"}
	assert set(counts) == {"open_loans_count", "books_count"}
	assert counts["open_loans_count"]["url"] == "/api/method/frappe.client.get_count"
	assert counts["open_loans_count"]["params"] == {"doctype": "Loan", "filters": {"status": ["=", "On Loan"]}}
	assert counts["open_loans_count"]["name"] == f"deskai-{hashlib.sha256(b'library:today:open_loans_count').hexdigest()}"


def test_table_rows_dates_badges_hairlines_and_row_action():
	compiled = _compile(_plan())
	nodes = _by_id(compiled)
	assert nodes["rows-3"]["componentName"] == "Repeater"
	assert nodes["rows-3"]["componentProps"] == {"data": "{{ open_loans.data }}", "dataKey": "name"}
	row = nodes["row-3"]
	assert row["baseStyles"]["borderWidth"] == "0px 0px 1px 0px"
	assert "border" not in row["baseStyles"]
	head = nodes["table-head-3"]
	assert row["baseStyles"]["display"] == head["baseStyles"]["display"] == "grid"
	assert row["baseStyles"]["gridTemplateColumns"] == head["baseStyles"]["gridTemplateColumns"] == "minmax(0, 2fr) minmax(0, 1fr) minmax(0, 1fr) 96px"
	assert row["baseStyles"]["width"] == "100%"
	assert nodes["rows-3"]["baseStyles"]["flexDirection"] == "column" and nodes["rows-3"]["baseStyles"]["flexWrap"] == "nowrap"
	assert row["tabletStyles"]["gridTemplateColumns"] == "minmax(0, 1fr) auto"
	assert head["tabletStyles"] == {"display": "none"}
	assert nodes["cell-3-2"]["tabletStyles"] == {"display": "none"}  # folded into the meta line
	assert nodes["cell-3-3"]["tabletStyles"]["gridColumn"] == "2"  # badge sits right of the title
	meta = nodes["meta-3"]
	assert meta["baseStyles"]["display"] == "none" and meta["tabletStyles"]["display"] == "block"
	assert "dataItem.due_date" in meta["componentProps"]["text"] and ".join(" in meta["componentProps"]["text"]
	date = nodes["cell-3-2-text"]["componentProps"]["text"]
	assert "dataItem.due_date" in date and "'Dec'" in date and "toISOString" not in date
	badge = nodes["cell-3-3-badge"]
	assert badge["componentName"] == "Badge" and badge["componentProps"]["variant"] == "subtle"
	for word, colour in (("Overdue", "red"), ("Returned", "green"), ("On Loan", "blue")):
		assert f"'{word}'" in badge["componentProps"]["theme"] and f"'{colour}'" in badge["componentProps"]["theme"]
	assert "'gray'" in badge["componentProps"]["theme"]
	action = nodes["row-action-3-controls"]
	assert action["componentProps"] == {"actions": ["return_book"], "loan": "{{ dataItem.name }}"}
	assert nodes["row-action-3"]["visibilityCondition"] == "{{ dataItem.status !== 'Returned' }}"
	listing = next(r for r in compiled["resources"] if r["resource_name"] == "open_loans")
	assert listing["fields"] == ["book", "due_date", "status", "name"]


def test_empty_state_defaults_and_content():
	nodes = _by_id(_compile(_plan()))
	empty = nodes["empty-3"]
	assert empty["visibilityCondition"] == "{{ !open_loans.loading && (open_loans.data || []).length === 0 }}"
	assert nodes["empty-3-title"]["componentProps"]["text"] == "Nothing on loan"
	assert nodes["empty-3-icon-glyph"]["componentName"] == "Icon"
	assert nodes["table-3"]["visibilityCondition"] == "{{ (open_loans.data || []).length > 0 }}"
	default = _by_id(_compile(_plan(), 1))
	assert default["empty-1-title"]["componentProps"]["text"] == "No book records yet"
	assert "empty-1-cta" not in default


def test_link_column_routes_to_a_declared_page():
	link = _by_id(_compile(_plan(), 1))["cell-1-1-link"]
	assert link["componentProps"]["route"] == "/"


def test_sidebar_shell_with_active_route_and_responsive_collapse():
	for index, active in ((0, "today"), (1, "catalog")):
		compiled = _compile(_plan(), index)
		nodes = _by_id(compiled)
		root = compiled["blocks"][0]
		assert "page-navigation" not in nodes
		shell = root["children"][0]
		assert shell["baseStyles"]["flexDirection"] == "row"
		assert shell["tabletStyles"]["flexDirection"] == "column"
		rail = nodes["shell-navigation"]
		assert rail["baseStyles"]["width"] == "232px" and rail["baseStyles"]["flexDirection"] == "column"
		assert rail["tabletStyles"]["flexDirection"] == "row" and rail["tabletStyles"]["overflowX"] == "auto"
		variants = {n["componentProps"]["route"]: n["componentProps"]["variant"] for n in rail["children"] if n["componentName"] == "Button"}
		assert variants == {"/": "subtle" if active == "today" else "ghost", "/catalog": "subtle" if active == "catalog" else "ghost"}
		inner = nodes["content-inner"]
		assert inner["baseStyles"]["maxWidth"] == "1240px" and inner["baseStyles"]["gap"] == "24px"
		assert inner["mobileStyles"]["padding"] == "16px 12px 40px"


def test_header_navigation_is_a_top_bar():
	plan = _plan()
	plan["app"]["navigation"] = "header"
	compiled = _compile(plan)
	assert compiled["blocks"][0]["children"][0]["baseStyles"]["flexDirection"] == "column"
	assert _by_id(compiled)["shell-navigation"]["baseStyles"]["flexDirection"] == "row"


# ---- backward compatibility ----

def test_legacy_plan_keeps_link_bar_and_940_column():
	plan = _plan()
	del plan["app"]["navigation"]
	plan["pages"][0]["layout"] = [{"kind": "heading", "text": "Hello"}, {"kind": "record_list", "binding": "books"}]
	compiled = _compile(plan)
	main = compiled["blocks"][0]["children"][0]
	assert main["baseStyles"]["maxWidth"] == "940px"
	assert [c["componentId"] for c in main["children"][:2]] == ["page-heading", "page-navigation"]
	assert "shell" not in _by_id(compiled)
	assert compiled["resources"][0]["fields"] == ["title", "author"]


def test_draft_packages_lending_component_for_new_action_entry_points():
	review = validate_plan(_plan())
	assert any(drafts._uses_lending_component(b) for pg in review["pages"] for b in pg["layout"])
	plan = _plan()
	plan["pages"][0]["layout"] = plan["pages"][0]["layout"][1:2]
	review = validate_plan(plan)
	assert not any(drafts._uses_lending_component(b) for pg in review["pages"] for b in pg["layout"])


def test_component_block_has_compact_modes_and_keeps_inline_forms():
	block = component_packaging._component_block()
	nodes = {n["componentId"]: n for n in _walk(block)}
	assert nodes["lending-issue-form"]["visibilityCondition"].startswith("{{ !props.trigger && !props.loan &&")
	assert nodes["lending-trigger"]["visibilityCondition"] == "{{ !props.loan && !!props.trigger }}"
	assert nodes["lending-row-return-button"]["componentEvents"]["click"]["script"] == "returnBook(rowLoan, null)"
	assert "lending-pop-issue-form" in nodes
	assert nodes["lending-panel"]["baseStyles"]["position"] == "fixed"
	json.dumps(block)


def test_link_fields_show_target_titles_when_resolvable(monkeypatch):
	from huf.ai.deskai.studio_authoring import layout

	monkeypatch.setattr(layout, "_link_titles", lambda b: {"book": ("book_title", "book.title as book_title")} if b["id"] == "open_loans" else {})
	compiled = _compile(_plan())
	nodes = _by_id(compiled)
	assert nodes["cell-3-1-text"]["componentProps"]["text"] == "{{ (dataItem.book_title || dataItem.book) }}"
	listing = next(r for r in compiled["resources"] if r["resource_name"] == "open_loans")
	assert "book.title as book_title" in listing["fields"]
	assert listing["fields"][:3] == ["book", "due_date", "status"]


def test_link_titles_fall_back_to_ids_without_site_meta():
	from huf.ai.deskai.studio_authoring import layout

	assert layout._link_titles({"doctype": "Loan", "fields": ["book"]}) == {}
	assert _by_id(_compile(_plan()))["cell-3-1-text"]["componentProps"]["text"] == "{{ dataItem.book }}"


def test_trigger_panel_is_a_dialog_with_scrim_and_phone_bottom_sheet():
	nodes = {n["componentId"]: n for n in _walk(component_packaging._component_block())}
	scrim, panel = nodes["lending-scrim"], nodes["lending-panel"]
	assert scrim["baseStyles"]["position"] == "fixed" and "rgba" in scrim["baseStyles"]["backgroundColor"]
	assert scrim["componentEvents"]["click"]["script"] == "open.value = false"
	assert scrim["visibilityCondition"] == "{{ open }}"
	assert panel["baseStyles"]["top"] == "50%" and panel["baseStyles"]["transform"] == "translate(-50%, -50%)"
	assert panel["tabletStyles"]["bottom"] == "0px" and panel["tabletStyles"]["width"] == "100%"


def test_data_table_resource_always_includes_name_and_keys_rows_by_name():
	plan = _plan()
	compiled = _compile(plan)
	nodes = _by_id(compiled)
	listing = {r["resource_name"]: r for r in compiled["resources"]}
	assert "name" in listing["open_loans"]["fields"]
	compiled = _compile(plan, 1)
	listing = {r["resource_name"]: r for r in compiled["resources"]}
	assert "name" in listing["books"]["fields"]
	assert _by_id(compiled)["rows-1"]["componentProps"]["dataKey"] == "name"
	assert nodes["rows-3"]["componentProps"]["dataKey"] == "name"


def test_stat_count_name_collision_fails_at_validation():
	plan = _plan()
	plan["bindings"].append({**plan["bindings"][1], "id": "books_count"})
	with pytest.raises(ContractError, match="collides"):
		validate_plan(plan)


def test_data_table_overdue_flag_adds_red_badge_and_row_tint():
	plan = _plan()
	plan["pages"][0]["layout"][2]["overdue"] = {"date_field": "due_date"}
	nodes = _by_id(_compile(plan))
	badge = next(n for k, n in nodes.items() if k.endswith("-overdue"))
	assert badge["componentName"] == "Badge" and badge["componentProps"] == {"label": "Overdue", "theme": "red", "variant": "subtle", "size": "md"}
	assert "dataItem.due_date.slice(0, 10) < new Date().toISOString().slice(0, 10)" in badge["visibilityCondition"]
	assert "'Returned'" in badge["visibilityCondition"]
	tint = next(n for k, n in nodes.items() if k.startswith("row-tint-"))
	assert tint["visibilityCondition"] == badge["visibilityCondition"]
	assert tint["baseStyles"]["pointerEvents"] == "none"
	# the tint is opaque in the dark theme: it must paint behind the row text, never over it
	assert tint["baseStyles"]["zIndex"] == "-1"
	row = next(n for k, n in nodes.items() if any(c is tint for c in n.get("children") or []))
	assert row["baseStyles"]["isolation"] == "isolate" and row["baseStyles"]["position"] == "relative"


def test_data_table_overdue_flag_needs_a_date_field_of_the_source():
	plan = _plan()
	plan["pages"][0]["layout"][2]["overdue"] = {"date_field": "status"}
	with pytest.raises(ContractError, match="Date or Datetime"):
		validate_plan(plan)
	plan["pages"][0]["layout"][2]["overdue"] = {"date_field": "issued_on"}
	with pytest.raises(ContractError, match="field of the table"):
		validate_plan(plan)


# ---- access gate (W54) ----

def test_navigation_pages_carry_access_resource_and_panel():
	for index in (0, 1):
		compiled = _compile(_plan(), index)
		nodes = _by_id(compiled)
		access = [r for r in compiled["resources"] if r["resource_name"] == "app_access"]
		assert len(access) == 1 and access[0]["url"].endswith("studio_authoring.access.app_access")
		assert access[0]["params"] == {"app": "library"} and access[0]["resource_type"] == "API Resource"
		shell = nodes["shell"]
		assert "app_access.loading" in shell["visibilityCondition"]
		panel = nodes["access-panel"]
		assert "can_read === false" in panel["visibilityCondition"]
		assert "You don't have access to Library." == nodes["access-title"]["componentProps"]["text"]
		assert nodes["access-home"]["componentProps"]["label"] == "Go to desk home" and nodes["access-home"]["componentProps"]["href"] == "/app"
		assert "guest" in nodes["access-login"]["visibilityCondition"]
		# the role is parenthesised so `'text' + a && b` cannot drop the leading text
		assert "'Ask an administrator for the ' + (app_access.data && app_access.data.missing_role_hint) + ' role.'" in nodes["access-hint"]["componentProps"]["text"]


def test_legacy_plan_has_no_access_resource_or_panel():
	plan = _plan()
	del plan["app"]["navigation"]
	compiled = _compile(plan)
	assert all(r["resource_name"] != "app_access" for r in compiled["resources"])
	assert "access-panel" not in _by_id(compiled)
