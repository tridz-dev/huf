"""Static quality checks: one test per check, plus the proposal wiring."""

from unittest import TestCase

from huf.ai.deskai.quality import checks


def text(cid, value, tag="p"):
	return {"componentId": cid, "componentName": "TextBlock", "componentProps": {"text": value, "tag": tag}}


def button(cid, label, route, variant="outline"):
	return {"componentId": cid, "componentName": "Button", "componentProps": {"label": label, "route": route, "variant": variant}}


def header(primary=True):
	kids = [text("t", "Loans", "h1")] + ([button("p", "Issue book", "/new", "solid")] if primary else [])
	return {"componentId": "page-header", "componentName": "div", "originalElement": "header", "children": kids}


def page(*children, header_=True):
	return [{"componentId": "root", "componentName": "div", "children": [*([header()] if header_ else []), *children]}]


def kinds(findings):
	return [f["check"] for f in findings]


def empty(name="loans", cta=True):
	return {
		"componentId": "empty-1",
		"componentName": "div",
		"visibilityCondition": f"{{{{ !{name}.loading && ({name}.data || []).length === 0 }}}}",
		"children": [button("c", "Issue book", "/x")] if cta else [text("e", "Nothing yet")],
	}


def repeater(name="loans"):
	return {"componentId": "rows", "componentName": "Repeater", "componentProps": {"data": f"{{{{ {name}.data }}}}"}, "children": []}


class TestQualityChecks(TestCase):
	def test_clean_page_has_no_findings(self):
		self.assertEqual(checks.check_compiled_page(page(repeater(), empty())), [])

	def test_header_required(self):
		blocks = [{"componentId": "root", "componentName": "div", "children": [button("p", "Go", "/a", "solid")]}]
		self.assertIn("page_header", kinds(checks.check_compiled_page(blocks)))

	def test_exactly_one_primary(self):
		self.assertIn("primary_action", kinds(checks.check_compiled_page(page(button("b", "Another", "/b", "solid")))))
		blocks = page(header_=False, *[text("h", "Home", "h1")])
		self.assertIn("primary_action", kinds(checks.check_compiled_page(blocks)))

	def test_link_field_without_title(self):
		blocks = page(text("m", "{{ dataItem.member }}"))
		found = checks.check_compiled_page(blocks, field_types={"member": "Link"})
		self.assertIn("link_title", kinds(found))
		joined = page(text("m", "{{ (dataItem.member_full_name || dataItem.member) }}"))
		self.assertNotIn("link_title", kinds(checks.check_compiled_page(joined, field_types={"member": "Link"})))

	def test_raw_iso_date(self):
		blocks = page(text("d", "{{ dataItem.due_date }}"))
		self.assertIn("raw_date", kinds(checks.check_compiled_page(blocks, field_types={"due_date": "Date"})))
		self.assertIn("raw_date", kinds(checks.check_compiled_page(blocks)))
		formatted = page(text("d", "{{ dataItem.due_date ? dataItem.due_date.slice(0, 4) : '' }}"))
		self.assertNotIn("raw_date", kinds(checks.check_compiled_page(formatted)))

	def test_empty_state_missing_and_without_action(self):
		self.assertIn("empty_state", kinds(checks.check_compiled_page(page(repeater()))))
		found = checks.check_compiled_page(page(repeater(), empty(cta=False)))
		self.assertEqual(kinds(found), ["empty_state"])
		self.assertIn("next action", found[0]["message"])

	def test_duplicate_destination(self):
		many = [button(f"b{i}", f"Open {i}", "/loans") for i in range(3)]
		self.assertIn("duplicate_destination", kinds(checks.check_compiled_page(page(*many))))
		self.assertNotIn("duplicate_destination", kinds(checks.check_compiled_page(page(*many[:2]))))

	def test_stat_cards_limit(self):
		stats = {"componentId": "stats-1", "componentName": "div", "children": [{"componentId": f"s{i}", "componentName": "div"} for i in range(5)]}
		self.assertIn("stat_cards", kinds(checks.check_compiled_page(page(stats))))

	def test_sentence_case(self):
		self.assertIn("sentence_case", kinds(checks.check_compiled_page(page(button("b", "Issue A New Book", "/b")))))
		self.assertNotIn("sentence_case", kinds(checks.check_compiled_page(page(button("b", "Issue a new book", "/b")))))

	def test_phone_columns(self):
		row = {"componentId": "row", "componentName": "div", "baseStyles": {"gridTemplateColumns": "1fr 1fr 1fr 1fr"}}
		self.assertIn("phone_columns", kinds(checks.check_compiled_page(page(row))))
		row["tabletStyles"] = {"gridTemplateColumns": "minmax(0, 1fr) auto"}
		self.assertNotIn("phone_columns", kinds(checks.check_compiled_page(page(row))))

	def test_blueprint_checks(self):
		blueprint = {
			"doctypes": [
				{"name": "Loan", "fields": [{"fieldname": "member", "fieldtype": "Link", "options": "Member"}]},
				{"name": "Member", "fields": [{"fieldname": "age", "fieldtype": "Int"}]},
			],
			"reports": [{"name": "Open Loans", "doctype": "Loan", "columns": ["member"]}],
			"home": {"lists": [{"label": "Open Loans", "doctype": "Loan"}], "counts": [{"label": "x", "doctype": "Loan"}] * 5},
		}
		found = kinds(checks.check_blueprint(blueprint))
		for expected in ("primary_action", "stat_cards", "link_title", "empty_state"):
			self.assertIn(expected, found)

	def test_summary_marks_repair(self):
		self.assertTrue(checks.summarize([{"check": "x"}])["repair_suggested"])
		self.assertFalse(checks.summarize([])["repair_suggested"])


class TestStudioPlanIntegration(TestCase):
	def test_plan_with_bare_list_and_two_primaries_is_flagged(self):
		plan = {
			"version": 2,
			"app": {"title": "Library", "slug": "library"},
			"pages": [{"id": "loans", "title": "Loans", "route": "/", "layout": [
				{"kind": "heading", "text": "Book loans"},
				{"kind": "record_list", "binding": "open_loans"},
			]}],
			"bindings": [{"id": "open_loans", "kind": "document_list", "doctype": "Loan", "fields": ["book", "due_date"], "filters": [], "sort": {"field": "due_date", "order": "ASC"}, "limit": 20}],
			"actions": [],
		}
		found = checks.check_studio_plan(plan, field_types={"book": "Link", "due_date": "Date"})
		self.assertEqual(
			{"primary_action", "link_title", "raw_date", "empty_state"}, set(kinds(found)) & {"primary_action", "link_title", "raw_date", "empty_state"}
		)


def test_w33_unset_overdue_status_in_blueprint():
	bp = {
		"doctypes": [{"name": "Loan", "fields": [{"fieldname": "status", "fieldtype": "Select", "options": "Issued\nReturned\nOverdue"}]}],
		"home": {
			"primary": {"label": "Issue", "doctype": "Loan", "open": "new"},
			"counts": [{"label": "Overdue loans", "doctype": "Loan", "filters": [["status", "=", "Overdue"]]}, {"label": "On loan", "doctype": "Loan", "filters": [["status", "=", "Issued"]]}],
		},
		"reports": [],
	}
	found = [f for f in checks.check_blueprint(bp) if f["check"] == "unset_status_value"]
	assert len(found) == 1 and "Overdue" in found[0]["message"]


def test_w33_unset_value_in_studio_plan():
	from unittest.mock import patch

	plan = {
		"actions": [{"kind": "transition", "doctype": "Loan", "field": "status", "to": "Returned", "from": []}],
		"bindings": [
			{"id": "a", "doctype": "Loan", "filters": [["status", "=", "Overdue"]]},
			{"id": "b", "doctype": "Loan", "filters": [["status", "=", "Returned"]]},
			{"id": "c", "doctype": "Loan", "filters": [["status", "=", "Issued"]]},
		],
	}
	df = type("DF", (), {"fieldtype": "Select", "options": "Issued\nReturned\nOverdue", "default": None})()
	meta = type("M", (), {"get_field": lambda self, f: df})()
	with patch("frappe.get_meta", return_value=meta):
		found = checks.check_unset_select_values_plan(plan)
	assert [f["where"] for f in found] == ["binding:a"]
