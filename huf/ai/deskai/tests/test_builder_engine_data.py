"""Record source rules and the generated data script, executed the way Builder's restricted executor runs it."""

# ruff: noqa: S101, S102

from types import SimpleNamespace

import pytest

from huf.ai.deskai.builder_authoring import data, validator
from huf.ai.deskai.builder_authoring.data import fields, script
from huf.ai.deskai.tests import builder_engine_fake as fakes


@pytest.fixture
def site(monkeypatch):
	return fakes.install(monkeypatch)


def normalize(raw, detail=False, route=""):
	ctx = validator.ValidateContext()
	return data.normalize_source(raw, ctx, detail=detail, route=route), {e["path"]: e for e in ctx.errors}


def run(code, site, form=None):
	"""Execute with RestrictedPython and only the names Builder's smaller executor has."""
	restricted = pytest.importorskip("RestrictedPython")
	from RestrictedPython import Guards

	class Data(dict):
		__getattr__ = dict.get
		__setattr__ = dict.__setitem__

	out = Data()
	db = SimpleNamespace(count=site.db.count, get_all=lambda dt, **kw: [{k: r.get(k) for k in kw["fields"]} for r in site.get_all(dt, **kw)])
	names = dict(restricted.safe_globals)
	names.update(
		_getattr_=Guards.safer_getattr, _getitem_=lambda o, k: o[k], _getiter_=iter, _write_=lambda o: o,
		frappe=SimpleNamespace(db=db, form_dict=form or {}), list=list, dict=dict,
	)  # fmt: skip
	exec(restricted.compile_restricted(code, "<page>", "exec"), names, {"data": out})
	return out


def test_list_script_filters_escapes_and_formats(site):
	source, errors = normalize(fakes.SOURCE)
	assert not errors
	out = run(data.page_script(source), site)
	assert (out.has_records, out.no_records, len(out.records)) == (True, False, 1)
	row = out.records[0]
	assert row["title"] == "Tides &amp; &lt;b&gt;Bones&lt;/b&gt;"
	assert row["url"] == "/books/B%201"
	assert row["image"] == "/files/a.jpg"
	assert (row["meta_1"], row["meta_2"], row["meta_3"]) == ("O&quot;Neil", "1,200", "09 Mar 2024")
	assert row["summary"] == "One Two &amp; x"


def test_detail_script_repeats_the_public_filter(site):
	source, errors = normalize(fakes.detail()["source"], detail=True, route="books/:book")
	assert not errors
	code = data.page_script(source)
	found = run(code, site, {"book": "B 1"})
	assert found.found and not found.missing
	assert found.record["summary"] == "One<br>Two &amp; x"
	assert found.metatags == {"title": found.title, "description": "One Two &amp; x", "image": "/files/a.jpg"}
	for key in ({"book": "B2"}, {"book": "nope"}, {}, {"book": ["like", "%"]}):
		out = run(code, site, key)
		assert out.missing and not out.found and out.record == {} and "title" not in out


def test_body_keeps_paragraphs_and_shortens_the_summary(site):
	raw = fakes.detail()["source"]
	raw["fields"].update(summary="notes", body="blurb")
	site.tables["Book"]["B 1"]["notes"] = "word " * 100
	source, errors = normalize(raw, detail=True, route="books/:book")
	assert not errors
	record = run(data.page_script(source), site, {"book": "B 1"}).record
	assert record["body"] == "One<br>Two &amp; x"
	assert record["summary"].endswith("...") and len(record["summary"]) <= 223


@pytest.mark.parametrize(
	("value", "expected"),
	[
		("https://x.test/a.png", "https://x.test/a.png"),
		("//evil.test/a.png", ""),
		("/private/files/a.png", ""),
		("javascript:alert(1)", ""),
		('/files/a".png', "/files/a&quot;.png"),
		(None, ""),
	],
)
def test_image_addresses(site, value, expected):
	site.tables["Book"]["B 1"]["cover"] = value
	source, _ = normalize(fakes.SOURCE)
	assert run(data.page_script(source), site).records[0]["image"] == expected


def test_record_key_with_a_slash_or_markup_gets_no_unsafe_link(site):
	source, _ = normalize(fakes.SOURCE)
	code = data.page_script(source)
	site.tables["Book"]["B 1"]["name"] = "a/b"
	assert run(code, site).records[0]["url"] == ""
	site.tables["Book"]["B 1"]["name"] = "a\"'<>&?#%"
	assert run(code, site).records[0]["url"] == "/books/a%22%27%3C%3E%26%3F%23%25"


def test_empty_values_do_not_print_none(site):
	site.tables["Book"]["B 1"].update(author=None, price=None, released=None, blurb=None)
	source, _ = normalize(fakes.SOURCE)
	row = run(data.page_script(source), site).records[0]
	assert (row["meta_1"], row["meta_2"], row["meta_3"], row["summary"]) == ("", "", "", "")


def test_filter_values_are_literals(site):
	hostile = "x']]) or frappe.db.sql('drop') #\n\"\"\""
	source, errors = normalize({**fakes.SOURCE, "public_filter": {"author": hostile}})
	assert not errors
	code = data.page_script(source)
	assert repr(hostile) in code
	assert run(code, site).no_records is True


def test_script_is_deterministic_and_uses_only_needed_helpers(site):
	source, _ = normalize({"doctype": "Book", "fields": {"title": "title"}, "all_public": True})
	code = data.page_script(source)
	assert code == data.page_script(source)
	assert "def segment" not in code and "def day" not in code
	assert data.page_script(None) == ""
	for text in script.HELPERS.values():
		data.check_script(text)


@pytest.mark.parametrize("name", ["pin", "bank_account", "cost", "buyer", "internal", "owner", "titel"])
def test_private_and_unknown_fields_are_refused(site, name):
	_, errors = normalize({**fakes.SOURCE, "fields": {"title": "title", "meta": [name]}})
	error = errors["source.fields.meta[0]"]
	assert name not in error["allowed"]
	if name == "titel":
		assert error["fix"] == "Use 'title'."


def test_private_fields_cannot_be_filtered_or_sorted_either(site):
	_, errors = normalize({**fakes.SOURCE, "public_filter": {"cost": 5}, "order_by": "pin desc", "key": "bank_account"})
	assert set(errors) == {"source.public_filter.cost", "source.order_by", "source.key"}


def test_doctype_refusals(site):
	site.add_meta("User", "Core", [("full_name", "Data")])
	site.add_meta("Agent Run", "Huf", [("title", "Data")])
	site.add_meta("Salary Slip", "HR", [("title", "Data")])
	site.add_meta("Shop Settings", "Library", [("title", "Data")], issingle=1)
	site.denied.add(("Web Page", "read"))
	expected = {
		"User": "sensitive_doctype", "Agent Run": "sensitive_doctype", "Salary Slip": "sensitive_doctype",
		"Shop Settings": "unsupported_doctype", "Web Page": "not_permitted", "Boook": "unknown_doctype", None: "unknown_doctype",
	}  # fmt: skip
	for doctype, code in expected.items():
		_, errors = normalize({**fakes.SOURCE, "doctype": doctype})
		assert errors["source.doctype"]["code"] == code
	_, errors = normalize({**fakes.SOURCE, "doctype": "Boook"})
	assert errors["source.doctype"]["fix"] == "Use 'Book'."


def test_author_who_sees_only_some_records_is_refused(site):
	site.conf["partial"] = ("Book",)
	assert normalize(fakes.SOURCE)[1]["source.doctype"]["code"] == "restricted_records"


def test_row_rules_come_from_frappe(monkeypatch):
	import sys

	fake = SimpleNamespace(PermissionError=fakes.FakePermissionError)
	monkeypatch.setattr(fields, "frappe", fake)
	answer = {"value": ""}

	def conditions(doctype):
		if answer["value"] is None:
			raise fakes.FakePermissionError
		return answer["value"]

	monkeypatch.setitem(sys.modules, "frappe.desk.reportview", SimpleNamespace(build_match_conditions=conditions))
	assert fields.sees_every_record("Book") is True
	for value in ("`tabBook`.owner = 'x'", None):
		answer["value"] = value
		assert fields.sees_every_record("Book") is False


def test_exposure_must_be_explicit(site):
	raw = {key: value for key, value in fakes.SOURCE.items() if key != "public_filter"}
	error = normalize(raw)[1]["source.public_filter"]
	assert error["code"] == "exposure_unconfirmed" and "published" in error["fix"] and "all_public" in error["fix"]
	for empty in ({}, None, []):
		assert "source.public_filter" in normalize({**raw, "public_filter": empty})[1]
	assert normalize({**raw, "all_public": "yes"})[1]["source.all_public"]["code"] == "wrong_type"
	assert normalize({**fakes.SOURCE, "all_public": True})[1]["source.all_public"]["code"] == "conflict"
	assert normalize({**raw, "all_public": True})[0]["all_public"] is True


def test_filter_values_are_typed(site):
	bad = {"published": "yes", "status": "Lsted", "price": float("nan"), "released": "soon", "author": ["~", "x"], "isbn": ["in", []]}
	_, errors = normalize({**fakes.SOURCE, "public_filter": bad})
	assert set(errors) == {f"source.public_filter.{name}" for name in bad}
	assert errors["source.public_filter.status"]["fix"] == "Use 'Listed'."
	good = {"published": True, "status": ["in", ["Listed", "Sold"]], "price": [">", 5], "released": ["is", "set"]}
	source, errors = normalize({**fakes.SOURCE, "public_filter": good})
	assert not errors
	assert source["public_filter"]["published"] == ["=", 1]


def test_every_source_problem_in_one_pass(site):
	raw = {
		"doctype": "Book", "fields": {"title": "nam", "meta": ["pin"], "body": "blurb"}, "public_filter": {"publishd": 1},
		"order_by": "title; drop", "limit": 500, "detail_route": ":book", "extra": 1,
	}  # fmt: skip
	_, errors = normalize(raw)
	assert set(errors) == {
		"source.fields.title", "source.fields.meta[0]", "source.fields.body", "source.public_filter.publishd",
		"source.order_by", "source.limit", "source.detail_route", "source.extra",
	}  # fmt: skip


def test_exposure_summary_and_findings(site):
	source, _ = normalize({**fakes.SOURCE, "fields": {"title": "title", "meta": ["supplier_email"]}, "key": "author", "limit": 1})
	site.add_rows("Book", [{"name": "B3", "title": "C", "author": "a/b", "published": 1}])
	shown = data.exposure(source)
	assert shown["matching_records"] == 2 and shown["personal_fields"] == ["supplier_email"]
	assert "Anyone can see Title, Supplier email, Author of Book: records where published = 1" in shown["text"]
	checks = {f["check"] for f in data.source_findings(source, shown)}
	assert checks == {"personal_data", "truncated", "key_not_unique", "key_has_slash"}
	assert data.exposure(None) is None


def test_bound_exposure_ignores_counts(site):
	source, _ = normalize(fakes.SOURCE)
	before = data.exposure(source)
	site.add_rows("Book", [{"name": "B3", "title": "C", "published": 1}])
	after = data.exposure(source)
	assert before != after and data.bound_exposure(before) == data.bound_exposure(after)
	assert set(data.bound_exposure(after)) == {"doctype", "fields", "filter", "all_public"}
	assert data.bound_exposure({"unknown": True, "text": "x"}) == {"unknown": True} and data.bound_exposure(None) is None


def test_filter_that_excludes_nothing_is_reported(site):
	source, _ = normalize({**fakes.SOURCE, "public_filter": {"title": ["is", "set"]}})
	shown = data.exposure(source)
	assert "every record now" in shown["text"]
	assert "filter_hides_nothing" in {f["check"] for f in data.source_findings(source, shown)}


def test_inspect_lists_only_usable_fields(site):
	names = {row["fieldname"] for row in fields.safe_fields("Book")}
	assert {"title", "cover", "blurb", "status"} <= names
	assert not names & {"pin", "bank_account", "cost", "buyer", "internal"}
	assert fields.publish_hints("Book") == ["published", "status"]
	assert "Book" in fields.readable_doctypes() and "Builder Page" not in fields.readable_doctypes()



def test_doctypes_made_on_the_site_are_customer_data(site):
	for module in ("Custom", "Desk", "Builder", "Core", "Huf"):
		site.add_meta(f"Trip {module}", module, [("title", "Data")], custom=1)
		site.add_meta(f"Inner {module}", module, [("title", "Data")])
		assert fields.doctype_refusal(f"Trip {module}") is None
		assert fields.doctype_refusal(f"Inner {module}")[0] == "sensitive_doctype"
	site.add_meta("Training Session", "Custom", [("title", "Data")], custom=1)
	site.add_meta("Staff Salary", "Custom", [("title", "Data")], custom=1)
	assert fields.doctype_refusal("Training Session") is None
	assert fields.doctype_refusal("Staff Salary")[0] == "sensitive_doctype"
	names = fields.readable_doctypes()
	assert {"Trip Custom", "Trip Desk", "Book"} <= set(names) and "Inner Desk" not in names


def test_entries_say_how_a_value_reads(site):
	raw = {
		**fakes.SOURCE,
		"fields": {
			"title": "title",
			"meta": [
				{"field": "released", "label": "Since"},
				{"field": "price", "suffix": "coins"},
				{"field": "status", "values": {"Listed": "On <shelf>".replace("<", "").replace(">", "")}},
				{"field": "published", "values": {"1": "Yes & sold"}},
			],
		},
	}
	source, errors = normalize(raw)
	assert not errors
	assert source["fields"]["meta"] == ["released", "price", "status", "published"]
	row = run(data.page_script(source), site).records[0]
	assert [row[f"meta_{i}"] for i in range(1, 5)] == ["Since 09 Mar 2024", "1,200 coins", "On shelf", "Yes &amp; sold"]
	site.tables["Book"]["B 1"].update(released=None, price=None, status="Sold")
	row = run(data.page_script(source), site).records[0]
	assert [row[f"meta_{i}"] for i in range(1, 4)] == ["", "", "Sold"]


@pytest.mark.parametrize(
	"key,price,shown",
	[("1000", 1000, "Full"), ("1,000", 1000, "Full"), ("1250000", 1250000.0, "Full"), ("1000.5", 1000.5, "Full"), ("0", 0, "Full"), ("1000", 1001, "1,001")],
)
def test_value_labels_match_large_numbers(site, key, price, shown):
	raw = {**fakes.SOURCE, "fields": {"title": "title", "meta": [{"field": "price", "values": {key: "Full"}}]}}
	source, errors = normalize(raw)
	site.tables["Book"]["B 1"]["price"] = price
	assert not errors and run(data.page_script(source), site).records[0]["meta_1"] == shown


def test_facts_labels_and_bad_entries(site):
	raw = fakes.detail()["source"]
	raw["fields"]["facts"] = [{"field": "isbn", "label": "Number"}, {"field": "published", "values": {"0": "Out"}}]
	source, errors = normalize(raw, detail=True, route="books/:book")
	assert not errors and source["labels"]["isbn"] == "Number"
	record = run(data.page_script(source), site, {"book": "B 1"}).record
	assert (record["fact_2"], record.get("fact_1")) == ("Yes", "")
	bad = [
		{"field": "status", "values": {"Lsted": "x"}}, {"field": "published", "values": {"maybe": "x"}},
		{"field": "pin"}, {"feild": "title"},
	]  # fmt: skip
	_, errors = normalize({**fakes.SOURCE, "fields": {"title": "title", "meta": bad}})
	assert errors["source.fields.meta[0].values.Lsted"]["allowed"] == ["Draft", "Listed", "Sold"]
	assert {"source.fields.meta[1].values.maybe", "source.fields.meta[2].field", "source.fields.meta[3].feild"} <= set(errors)
	_, errors = normalize({**fakes.SOURCE, "fields": {"title": "title", "meta": [{"field": "title", "suffix": "{{ x }}"}]}})
	assert errors["source.fields.meta[0].suffix"]["code"] == "template_code"
