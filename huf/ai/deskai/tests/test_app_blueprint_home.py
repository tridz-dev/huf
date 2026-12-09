"""Blueprint `home` validation and compilation into native workspace records."""

# ruff: noqa: S101

import copy
import json
from types import SimpleNamespace

import pytest

from huf.ai.deskai import contracts
from huf.ai.deskai.app_builder import apply, home, validation

TITLE = "Library Desk"


class Doc(dict):
	"""Minimal stand-in for a frappe document recording inserts."""

	def __init__(self, values, log, existing=None):
		super().__init__(values)
		self.log = log
		self.name = values.get("name") or values.get("label") or values.get("module_name")

	def insert(self):
		self.log.append(("insert", self["doctype"], dict(self)))
		return self

	def save(self):
		self.log.append(("save", self["doctype"], dict(self)))


@pytest.fixture
def boundary(monkeypatch):
	log = []
	existing = {("Role", "Staff")}
	db = SimpleNamespace(
		exists=lambda doctype, name=None: (doctype, name) in existing,
		get_value=lambda doctype, name, field: (None,) if isinstance(field, list) else int(field == "desk_access"),
		set_value=lambda *args: log.append(("set_value", *args)),
		get_default=lambda key: None,
		set_default=lambda *args: log.append(("set_default", *args)),
	)

	def get_doc(*args):
		if len(args) == 1:
			return Doc(args[0], log)
		return Doc({"doctype": args[0], "name": args[1]}, log)

	stub = SimpleNamespace(
		db=db, has_permission=lambda *a, **k: True, get_doc=get_doc, get_all=lambda *a, **k: [], clear_cache=lambda **k: None
	)
	monkeypatch.setattr(validation, "frappe", stub)
	monkeypatch.setattr(apply, "frappe", stub)
	monkeypatch.setattr(apply, "_require_builder", lambda: None)
	return SimpleNamespace(log=log, existing=existing)


def _spec(home_value=None):
	loan = {
		"name": "Loan",
		"fields": [
			{"label": "Title", "fieldname": "title", "fieldtype": "Data"},
			{"label": "Status", "fieldname": "status", "fieldtype": "Select", "options": "Issued\nReturned"},
		],
	}
	book = {"name": "Book", "fields": [{"label": "Title", "fieldname": "title", "fieldtype": "Data"}]}
	spec = {
		"title": TITLE,
		"role": "Staff",
		"doctypes": [loan, book],
		"reports": [{"name": "Open Loans", "doctype": "Loan", "columns": ["title"], "filters": []}],
	}
	if home_value is not None:
		spec["home"] = home_value
	return spec


def _home():
	return {
		"primary": {"label": "Issue Book", "doctype": "Loan", "open": "new"},
		"actions": [
			{
				"label": "Return Book",
				"doctype": "Loan",
				"open": "list",
				"filters": [["status", "=", "Issued"]],
				"group": "main",
			},
			{"label": "Register Book", "doctype": "Book", "open": "new", "group": "setup"},
		],
		"lists": [{"label": "On loan", "doctype": "Loan", "filters": [["status", "=", "Issued"]]}],
		"counts": [{"label": "Books on loan", "doctype": "Loan", "filters": [["status", "=", "Issued"]]}],
		"landing": True,
	}


def test_home_is_normalized_and_hash_stable_when_absent(boundary):
	with_home = validation.validate_blueprint(_spec(_home()))
	assert with_home["home"] == _home()
	assert "home" not in validation.validate_blueprint(_spec())


@pytest.mark.parametrize(
	("mutate", "message"),
	[
		(lambda h: h.update(extra=1), "home: unknown key 'extra'"),
		(lambda h: h["primary"].update(doctype="Nope"), "home.primary.doctype: got 'Nope'; allowed"),
		(lambda h: h["primary"].update(open="edit"), "home.primary.open: got 'edit'; allowed: list, new"),
		(lambda h: h["primary"].update(filters=[["status", "=", "Issued"]]), "only allowed with open 'list'"),
		(lambda h: h["primary"].update(bogus=1), "home.primary: unknown key 'bogus'"),
		(lambda h: h["primary"].update(label='Say "hi"'), "double quotes"),
		(lambda h: h["actions"][0].update(group="top"), "home.actions\\[0\\].group: got 'top'"),
		(lambda h: h["actions"][1].update(filters=[["title", "=", "x"]]), "only allowed with open 'list'"),
		(lambda h: h["actions"].append(dict(h["actions"][0])), "labels must be unique"),
		(lambda h: h.update(actions=[dict(h["actions"][1], label=f"A{i}") for i in range(7)]), "home.actions: has 7 item.*0 to 6"),
		(lambda h: h.update(lists=[h["lists"][0]] * 3), "home.lists: has 3 item.*0 to 2"),
		(lambda h: h.update(counts=[dict(h["counts"][0], label=f"C{i}") for i in range(5)]), "home.counts: has 5 item.*0 to 4"),
		(lambda h: h["counts"][0].update(label="<b>x</b>"), "plain text"),
		(lambda h: h["counts"][0].update(filters=[["status", "=", "Lost"]]), "Select field"),
		(lambda h: h.update(landing="yes"), "home.landing: expected boolean"),
	],
)
def test_invalid_home_is_rejected(boundary, mutate, message):
	value = copy.deepcopy(_home())
	mutate(value)
	with pytest.raises(contracts.ContractError, match=message):
		validation.validate_blueprint(_spec(value))


def test_standard_module_with_same_name_is_rejected(boundary):
	boundary.existing.add(("Module Def", TITLE))
	with pytest.raises(contracts.ContractError, match="belongs to an installed app"):
		validation.validate_blueprint(_spec())


def _inserted(log, doctype):
	return [row[2] for row in log if row[0] == "insert" and row[1] == doctype]


def test_apply_builds_native_home(boundary):
	result = apply.apply_blueprint(_spec(_home()))
	log = boundary.log
	module = _inserted(log, "Module Def")[0]
	assert module["module_name"] == TITLE
	assert module["custom"] == 1
	assert result["modules"] == [TITLE]
	assert {d["module"] for d in _inserted(log, "DocType")} == {TITLE}
	assert _inserted(log, "Report")[0]["module"] == TITLE
	workspace = _inserted(log, "Workspace")[0]
	assert workspace["module"] == TITLE
	blocks = json.loads(workspace["content"])
	assert [(b["type"], b["data"]["col"]) for b in blocks] == [("custom_block", 12)]
	assert not workspace.get("quick_lists")
	assert workspace["roles"] == [{"role": "Staff"}]
	block = _inserted(log, "Custom HTML Block")[0]
	assert block["roles"] == [{"role": "Staff"}]
	assert block["private"] == 0
	assert workspace["custom_blocks"][0]["custom_block_name"] == block["name"]
	assert not _inserted(log, "Number Card")
	hero = block["html"]
	assert 'data-huf-counts="' in hero and "Books on loan" in hero
	assert 'class="huf-home__label">Reports<' in hero and 'class="huf-home__label">Records<' in hero
	assert "/desk/query-report/" in hero or "huf_relative_report" in hero
	assert ("set_value", "Role", "Staff", "home_page", "/desk/library-desk") in log
	assert result["custom_blocks"] and not result["number_cards"]


def test_no_landing_leaves_role_alone_and_no_sidebar_call(boundary):
	value = _home()
	value["landing"] = False
	apply.apply_blueprint(_spec(value))
	assert not [row for row in boundary.log if row[0] == "set_value"]
	assert not hasattr(apply, "add_to_sidebar")


def test_blueprint_without_home_keeps_shortcut_layout_in_own_module(boundary):
	apply.apply_blueprint(_spec())
	workspace = _inserted(boundary.log, "Workspace")[0]
	assert workspace["module"] == TITLE
	blocks = json.loads(workspace["content"])
	assert {b["type"] for b in blocks} == {"shortcut"}
	assert not _inserted(boundary.log, "Custom HTML Block")
	assert not _inserted(boundary.log, "Number Card")


def test_existing_auto_workspace_is_adopted(boundary):
	blueprint = validation.validate_blueprint(_spec())
	# The new custom Module Def brings its own empty page of the same name.
	boundary.existing.add(("Workspace", TITLE))
	apply._save_workspace(blueprint, None)
	assert [row[:2] for row in boundary.log] == [("save", "Workspace")]
	assert boundary.log[0][2]["module"] == TITLE


def test_hero_html_escapes_and_has_no_script():
	hostile = {
		"primary": {"label": 'Tom & "Jerry"', "doctype": "Loan", "open": "new"},
		"actions": [
			{
				"label": "It's <ok>",
				"doctype": "Loan",
				"open": "list",
				"filters": [["title", "=", 'a"b&c']],
				"group": "main",
			}
		],
	}
	html = home.render_hero(hostile)
	assert "<script" not in html.lower()
	assert "Tom &amp; &quot;jerry&quot;" in html
	assert "It&#x27;s &lt;ok&gt;" in html
	assert 'href="/desk/loan?title=a%22b%26c"' in html
	assert "Setup" not in html


def test_hrefs():
	assert home.href({"doctype": "Book Copy", "open": "new"}) == "/desk/book-copy/new"
	assert home.href({"doctype": "Loan", "open": "list"}) == "/desk/loan"
	assert (
		home.href({"doctype": "Loan", "open": "list", "filters": [["status", "=", "Issued"], ["n", "=", 3]]})
		== "/desk/loan?status=Issued&n=3"
	)
	assert (
		home.href({"doctype": "Loan", "open": "list", "filters": [["status", "!=", "Issued"]]})
		== "/desk/loan"
	)
	assert (
		home.href({"doctype": "Loan", "open": "list", "filters": [["status", "=", "A"], ["n", ">", 1]]})
		== "/desk/loan"
	)


def test_hero_groups_primary_main_and_setup():
	html = home.render_hero(_home())
	assert html.index("huf-home__primary") < html.index("huf-home__peer") < html.index("huf-home__group")
	assert "Setup" in html
	assert "<script" not in home.HERO_CSS.lower()
	assert "max-width:480px" in home.HERO_CSS
	assert "var(--btn-default-bg)" in home.HERO_CSS


def test_counts_render_in_hero_not_as_native_cards(boundary):
	apply.apply_blueprint(_spec(_home()))
	assert not _inserted(boundary.log, "Number Card")
	assert home.sentence("Active Book Loans") == "Active book loans"
	assert home.sentence("ISBN Lookup") == "ISBN lookup"


def test_report_builders_share_the_apply_call_shape():
	"""apply_blueprint calls every report builder as (row, role, module)."""
	import inspect

	from huf.ai.deskai.app_builder import apply as apply_module
	from huf.ai.deskai.app_builder.relative_reports import persist_relative_report

	for builder in (persist_relative_report, apply_module._report):
		inspect.signature(builder).bind({}, "Librarian", "Book Lending Desk")


def _role_stub(monkeypatch, row, standard_perm=False):
	from types import SimpleNamespace

	from huf.ai.deskai.app_builder import apply as apply_module

	calls = []
	db = SimpleNamespace(
		get_value=lambda *a, **k: row,
		set_value=lambda *a, **k: calls.append(a),
	)

	def get_all(doctype, **kw):
		if doctype == "DocPerm":
			return ["Item"] if standard_perm else ["Loan"]
		return ["Item"] if standard_perm else []

	monkeypatch.setattr(apply_module, "frappe", SimpleNamespace(db=db, get_all=get_all))
	return apply_module, calls


def test_landing_never_repoints_a_standard_role(monkeypatch):
	apply_module, calls = _role_stub(monkeypatch, (None,), standard_perm=True)
	assert apply_module._set_landing("Stock User", "/desk/x")["status"] == "skipped"
	assert calls == []


def test_landing_keeps_an_existing_home_page(monkeypatch):
	apply_module, calls = _role_stub(monkeypatch, ("/desk/other",))
	result = apply_module._set_landing("Librarian", "/desk/x")
	assert result["status"] == "skipped" and result["reason"] == "role already has a home page"
	assert result["previous"] == "/desk/other" and "/desk/other" in result["message"]
	assert calls == []


def test_landing_sets_a_site_role_and_records_previous(monkeypatch):
	apply_module, calls = _role_stub(monkeypatch, (None,))
	assert apply_module._set_landing("Librarian", "/desk/x") == {"status": "set", "route": "/desk/x", "previous": None}
	assert calls == [("Role", "Librarian", "home_page", "/desk/x")]


def test_link_only_doctype_gets_a_fetched_title(monkeypatch):
	from huf.ai.deskai.app_builder import apply as apply_module

	captured = {}
	monkeypatch.setattr(
		apply_module, "frappe", SimpleNamespace(get_doc=lambda d: captured.update(doc=d) or d)
	)
	book = {"name": "Book", "fields": [{"fieldname": "title", "fieldtype": "Data"}]}
	loan = {
		"name": "Loan",
		"fields": [
			{"fieldname": "book", "label": "Book", "fieldtype": "Link", "options": "Book", "required": 1, "in_list_view": 1}
		],
	}
	apply_module._doc_type(loan, "Librarian", "Lib", {"Book": book, "Loan": loan})
	doc = captured["doc"]
	assert doc["title_field"] == "title" and doc["show_title_field_in_link"] == 1
	title = doc["fields"][-1]
	assert title["fetch_from"] == "book.title" and title["hidden"] == 1 and title["fieldtype"] == "Data"


def test_landing_decision_explains_a_skip(monkeypatch):
	apply_module, _ = _role_stub(monkeypatch, (None,), standard_perm=True)
	decision = apply_module.landing_decision("Stock User", "/desk/x")
	assert decision["status"] == "skipped" and "standard role" in decision["message"]


def test_ui_created_role_used_only_by_custom_doctypes_is_set(monkeypatch):
	apply_module, calls = _role_stub(monkeypatch, (None,))
	assert apply_module._set_landing("Clerk", "/desk/x")["status"] == "set"
	assert calls == [("Role", "Clerk", "home_page", "/desk/x")]


def test_lists_render_inside_hero_with_fixed_script_and_no_model_strings(boundary):
	value = _home()
	value["lists"][0]["label"] = "On loan & more"
	apply.apply_blueprint(_spec(value))
	block = _inserted(boundary.log, "Custom HTML Block")[0]
	assert block["script"] == home.HERO_SCRIPT
	for model_string in ("On loan", "Loan", "Issued", "Staff", TITLE):
		assert model_string not in block["script"]
	assert "innerHTML" not in block["script"] and "eval(" not in block["script"]
	assert "frappe.client.get_list" in block["script"]
	assert "On loan & more" not in block["html"]
	assert "On loan & more" not in block["html"]
	attr = block["html"].split('data-huf-lists="')[1].split('"')[0]
	config = json.loads(__import__("html").unescape(attr))[0]
	assert config["label"] == "On loan & more"
	assert config["route"] == "/desk/loan" and config["all_href"] == "/desk/loan?status=Issued"
	assert config["status"] == "status" and config["title"] == "title"
	assert json.loads(config["filters"]) == [["Loan", "status", "=", "Issued"]]
	assert json.loads(config["fields"])[:3] == ["name", "title", "status"]
	assert config["new_label"] == "Issue book"


def test_empty_home_lists_and_counts_are_filled_by_the_compiler(boundary):
	# depth is guaranteed by the compiler, not left to the model: an empty home still gets counts and lists
	value = _home()
	value["lists"] = []
	value["counts"] = []
	apply.apply_blueprint(_spec(value))
	block = _inserted(boundary.log, "Custom HTML Block")[0]
	assert block["script"] != ""
	assert 'data-huf-counts="' in block["html"] and 'data-huf-lists="' in block["html"]


def test_list_config_picks_status_date_and_hostile_attr_is_escaped():
	fields = [
		{"fieldname": "name_x", "fieldtype": "Data", "label": "N"},
		{"fieldname": "issued_on", "fieldtype": "Date", "label": "Issued on"},
		{"fieldname": "due", "fieldtype": "Date", "label": "Due date"},
		{"fieldname": "state", "fieldtype": "Select", "label": "State"},
	]
	item = {"label": 'x"><script>', "doctype": "Loan", "filters": [["due", "timespan", "this week"]]}
	cfg = home.list_config(item, fields, "name_x", "New Loan")
	assert cfg["date"] == "due" and cfg["status"] == "state"
	assert json.loads(cfg["filters"]) == [["Loan", "due", "Timespan", "this week"]]
	html = home.render_hero({"primary": None, "actions": []}, [cfg])
	assert "<script" not in html.lower() and 'x"><' not in html


def test_list_titles_use_linked_titles_overdue_and_readable_dates():
	fields = [
		{"fieldname": "book", "fieldtype": "Link", "label": "Book"},
		{"fieldname": "borrower", "fieldtype": "Link", "label": "Borrower"},
		{"fieldname": "status", "fieldtype": "Select", "label": "Status"},
		{"fieldname": "due_date", "fieldtype": "Date", "label": "Due date"},
	]
	cfg = home.list_config(
		{"label": "Due", "doctype": "Loan", "filters": []}, fields, None, "New", {"book": "book_title", "borrower": "full_name"}
	)
	assert cfg["title"] == "name" and cfg["overdue"] is True
	assert json.loads(cfg["fields"])[-2:] == ["book.book_title as huf_t0", "borrower.full_name as huf_t1"]
	assert cfg["link_aliases"] == ["huf_t0", "huf_t1"]
	assert "str_to_user" not in home.HERO_SCRIPT and "MONTHS" in home.HERO_SCRIPT and "Overdue" in home.HERO_SCRIPT
	assert "\\d" in home.HERO_SCRIPT


def test_link_only_doctype_gets_fetched_title_in_list_config(boundary):
	value = _home()
	spec = _spec(value)
	spec["reports"][0]["columns"] = ["book"]
	spec["doctypes"][0]["fields"] = [
		{"label": "Book", "fieldname": "book", "fieldtype": "Link", "options": "Book"},
		{"label": "Status", "fieldname": "status", "fieldtype": "Select", "options": "Issued\nReturned"},
	]
	apply.apply_blueprint(spec)
	block = _inserted(boundary.log, "Custom HTML Block")[0]
	attr = block["html"].split('data-huf-lists="')[1].split('"')[0]
	config = json.loads(__import__("html").unescape(attr))[0]
	assert config["title"] == "title"
	assert "book.title as huf_t0" in json.loads(config["fields"])


def test_display_labels_are_sentence_case_with_plural_collections():
	assert apply.display_label("Book Loan", "DocType") == "Book loans"
	assert apply.display_label("Library Category", "DocType") == "Library categories"
	assert apply.display_label("Overdue Loans") == "Overdue loans"
	assert apply.display_label("ISBN Lookup") == "ISBN lookup"
