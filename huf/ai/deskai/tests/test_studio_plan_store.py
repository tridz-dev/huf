"""Plan persistence (S4) and adding pages to an existing owned app (S7), against an in-memory Frappe. Runs without a bench."""

# ruff: noqa: S101

import copy
import json
from types import SimpleNamespace

import pytest

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring import (
	access,
	archetypes,
	drafts,
	existing_app,
	generic_actions,
	generic_packaging,
	layout,
	plan_store,
	validator,
)
from huf.ai.deskai.studio_authoring.plan import validate_plan

LOAN = {
	"book": {"label": "Book", "fieldtype": "Link", "options": "Book"},
	"borrower": {"label": "Borrower name", "fieldtype": "Data"},
	"due_date": {"label": "Due date", "fieldtype": "Date"},
	"status": {"label": "Status", "fieldtype": "Select", "options": "Open\nReturned\nLost"},
}
SPEC = generic_actions.SPEC_DOCTYPE


class Doc(SimpleNamespace):
	def get(self, key, default=None):
		return getattr(self, key, default)

	def check_permission(self, ptype):
		self._fake.has_permission(self.doctype, ptype, throw=True)

	def insert(self, **_):
		self._fake._insert(self)
		return self

	def save(self, **_):
		self._fake.docs[self.doctype][self.name] = self
		return self


class FakePermissionError(Exception):
	pass


class FakeFrappe:
	PermissionError = FakePermissionError
	ValidationError = ValueError

	def __init__(self):
		self.docs: dict[str, dict[str, Doc]] = {}
		self.denied: set[tuple[str, str]] = set()
		self.session = SimpleNamespace(user="owner@example.com")
		self.counter = 0
		self.db = SimpleNamespace(exists=self._exists, get_value=self._get_value)

	def _insert(self, doc):
		self.counter += 1
		table = self.docs.setdefault(doc.doctype, {})
		if doc.doctype == "Studio App":
			doc.name, doc.owner = doc.app_name, self.session.user
		elif doc.doctype == "Studio Page":
			doc.name = f"page-{self.counter}"
			for row in doc.resources:
				self.docs.setdefault("Studio Page Resource", {})[row["name"]] = Doc(doctype="Studio Page Resource", name=row["name"], _fake=self)
		elif doc.doctype == SPEC:
			doc.name = doc.spec_key
			assert doc.name not in table, "duplicate spec key"
		else:
			doc.name = f"{doc.doctype}-{self.counter}"
		doc.creation = doc.modified = f"2026-12-01 00:00:{self.counter:02d}"
		table[doc.name] = doc

	def has_permission(self, doctype, ptype="read", doc=None, throw=False):
		ok = (doctype, ptype) not in self.denied
		if not ok and throw:
			raise FakePermissionError(f"no {ptype} on {doctype}")
		return ok

	def get_doc(self, arg, name=None, **_):
		if isinstance(arg, dict):
			return Doc(**copy.deepcopy(arg), _fake=self)
		return self.docs[arg][name]

	def delete_doc(self, doctype, name, **_):
		self.docs[doctype].pop(name, None)

	def _match(self, doc, filters):
		for key, want in (filters or {}).items():
			have = getattr(doc, key, None)
			if isinstance(want, list) and want and want[0] == "like":
				if not str(have).startswith(want[1].rstrip("%")):
					return False
			elif have != want:
				return False
		return True

	def _exists(self, doctype, filt=None):
		if doctype == "DocType":
			return filt in {"Loan", "Studio App", "Studio Page", "Studio Page Resource", "Studio Component", SPEC}
		if isinstance(filt, dict):
			return any(self._match(d, filt) for d in self.docs.get(doctype, {}).values())
		return filt in self.docs.get(doctype, {})

	def _get_value(self, doctype, filt, fields="name", as_dict=False):
		docs = self.docs.get(doctype, {})
		doc = docs.get(filt) if isinstance(filt, str) else next((d for d in docs.values() if self._match(d, filt)), None)
		if doc is None:
			return None
		if isinstance(fields, list):
			return {f: getattr(doc, f, None) for f in fields} if as_dict else [getattr(doc, f, None) for f in fields]
		return getattr(doc, fields, None)

	def get_all(self, doctype, filters=None, fields=None, pluck=None, order_by=None, **_):
		rows = [d for d in self.docs.get(doctype, {}).values() if self._match(d, filters)]
		if pluck:
			return [getattr(d, pluck) for d in rows]
		return [{f: getattr(d, f, None) for f in (fields or ["name"])} for d in rows]

	def get_meta(self, doctype):
		def field(n):
			return SimpleNamespace(fieldname=n, label=LOAN[n]["label"], fieldtype=LOAN[n]["fieldtype"], options=LOAN[n].get("options", ""), read_only=0, reqd=0, default=None)

		return SimpleNamespace(fields=[field(n) for n in LOAN], get_field=field, istable=0, autoname="")

	def as_json(self, value):
		return json.dumps(value)


@pytest.fixture
def fake(monkeypatch):
	f = FakeFrappe()
	for module in (validator, generic_actions, generic_packaging, access, existing_app, drafts, plan_store):
		monkeypatch.setattr(module, "frappe", f)
	monkeypatch.setattr(validator, "_permitted_fields", lambda doctype: set(LOAN))
	monkeypatch.setattr(layout, "_link_titles", lambda b: {})
	return f


def fields_of(_doctype):
	return LOAN


HOME = {
	"app": "new:Library", "archetype": "work_queue", "title": "Open loans", "doctype": "Loan",
	"fields": ["book", "borrower", "due_date", "status"], "filters": [["status", "=", "Open"]], "group_by": "status",
	"primary_action": {"kind": "set_field", "field": "status", "to": "Returned"},
}
DUE = {"app": "library", "archetype": "schedule", "title": "Due dates", "doctype": "Loan", "fields": ["borrower", "due_date", "status"], "route": "/due-dates"}


def create_library(fake):
	return drafts.create_draft(archetypes.build_plan(HOME, fields_of), params=HOME)


def page_doc(fake, name):
	return fake.docs["Studio Page"][name]


# --- S4: stored plan recompiles byte-identical ---------------------------------------------------------------

def test_stored_plan_recompiles_byte_identical(fake):
	result = create_library(fake)
	page = page_doc(fake, result["pages"][0]["name"])
	record = plan_store.load_page_plan("library", "home")
	assert record["page"] == page.name and record["params"]["archetype"] == "work_queue"
	recompiled = plan_store.recompile(record)
	assert json.dumps(recompiled) == json.dumps(page.draft_blocks)  # plain bytes, not only canonical
	assert plan_store.canonical(recompiled) == plan_store.canonical(page.draft_blocks)
	assert plan_store.digest(recompiled) == record["blocks_sha256"]
	assert plan_store.provenance(record, page.draft_blocks) == plan_store.HUF_PLAN
	assert plan_store.regenerable(record, page.draft_blocks)


def test_stored_plan_matches_draft_for_every_archetype(fake):
	cases = {
		"overview": {"archetype": "overview", "group_by": "status", "fields": ["book", "status"]},
		"board": {"archetype": "board", "group_by": "status", "fields": ["borrower", "status"]},
		"entry": {"archetype": "entry", "fields": ["book", "borrower"]},
	}
	for name, extra in cases.items():
		fake.docs.clear()
		params = {**HOME, "primary_action": None, **extra} if name != "entry" else {**HOME, **extra, "primary_action": {"kind": "create_doc"}}
		params = {k: v for k, v in params.items() if v is not None}
		drafts.create_draft(archetypes.build_plan(params, fields_of), params=params)
		page = next(iter(fake.docs["Studio Page"].values()))
		record = plan_store.load_page_plan("library", "home")
		assert plan_store.canonical(plan_store.recompile(record)) == plan_store.canonical(page.draft_blocks), name


def test_hand_edit_makes_page_customized_and_not_regenerable(fake):
	result = create_library(fake)
	page = page_doc(fake, result["pages"][0]["name"])
	record = plan_store.load_page_plan("library", "home")
	edited = copy.deepcopy(page.draft_blocks)
	edited[0]["baseStyles"]["backgroundColor"] = "#fff"
	assert plan_store.provenance(record, edited) == plan_store.CUSTOMIZED
	assert not plan_store.regenerable(record, edited)
	assert plan_store.provenance(record, json.dumps(page.draft_blocks)) == plan_store.HUF_PLAN  # JSON text form
	assert plan_store.provenance(None, page.draft_blocks) == plan_store.CUSTOMIZED  # no stored plan: hand-owned
	assert plan_store.load_for_studio_page(page.name)[1] == plan_store.HUF_PLAN


def test_plan_row_is_dropped_with_the_app_and_ignores_recreated_apps(fake):
	create_library(fake)
	assert plan_store.load_page_plan("library", "home")
	fake.docs["Studio App"]["library"].creation = "changed"  # same name, different app
	assert plan_store.load_page_plan("library", "home") is None
	generic_actions.revoke_specs("library")
	assert not any(d.action.startswith(plan_store.PLAN_PREFIX) for d in fake.docs[SPEC].values())


def test_store_replaces_a_page_row(fake):
	create_library(fake)
	record = plan_store.load_page_plan("library", "home")
	plan_store.store_page_plan("library", {**record, "blocks_sha256": "x"})
	assert plan_store.load_page_plan("library", "home")["blocks_sha256"] == "x"
	assert sum(d.action.startswith(plan_store.PLAN_PREFIX) for d in fake.docs[SPEC].values()) == 1


# --- S7: add a page to an existing owned app ------------------------------------------------------------------

def test_add_page_to_existing_owned_app(fake):
	first = create_library(fake)
	spec_before = {k for k in fake.docs[SPEC] if not fake.docs[SPEC][k].action.startswith("__")}
	plan = archetypes.build_plan(DUE, fields_of, app_title="Library")
	assert plan["app"]["slug"] == "library" and plan["pages"][0]["route"] == "/due-dates"
	with pytest.raises(ContractError, match="home page"):
		validate_plan(plan)  # a brand-new app still needs "/"
	result = drafts.create_draft(plan, params=DUE)
	assert result["mode"] == "add_pages" and result["pages"][0]["route"] == "/due-dates"
	assert len(fake.docs["Studio App"]) == 1 and len(fake.docs["Studio Page"]) == 2
	assert result["navigation_updated"] == [first["pages"][0]["name"]]
	home = json.dumps(page_doc(fake, first["pages"][0]["name"]).draft_blocks)
	assert '"route": "/due-dates"' in home  # the earlier, untouched draft now lists the new page
	assert spec_before <= set(fake.docs[SPEC])  # existing action specs survive
	new = page_doc(fake, result["pages"][0]["name"])
	assert "shell-link-existing_" in json.dumps(new.draft_blocks)  # sidebar lists the page that was already there
	assert plan_store.provenance(plan_store.load_page_plan("library", "due_dates"), new.draft_blocks) == plan_store.HUF_PLAN
	record = plan_store.load_page_plan("library", "due_dates")
	assert json.dumps(plan_store.recompile(record)) == json.dumps(new.draft_blocks)
	assert access._stored("library")["doctypes"] == ["Loan"]


def test_existing_page_plan_still_reproduces_after_another_page_is_added(fake):
	first = create_library(fake)
	drafts.create_draft(archetypes.build_plan(DUE, fields_of, app_title="Library"))
	page = page_doc(fake, first["pages"][0]["name"])
	assert plan_store.regenerable(plan_store.load_page_plan("library", "home"), page.draft_blocks)


def test_hand_edited_page_is_not_touched_when_a_page_is_added(fake):
	first = create_library(fake)
	home = page_doc(fake, first["pages"][0]["name"])
	home.draft_blocks[0]["baseStyles"]["backgroundColor"] = "#fff"
	before = json.dumps(home.draft_blocks)
	result = drafts.create_draft(archetypes.build_plan(DUE, fields_of, app_title="Library"))
	assert "navigation_updated" not in result and json.dumps(home.draft_blocks) == before


def test_existing_app_checks_run_before_anything_is_written(fake):
	create_library(fake)
	plan = archetypes.build_plan(DUE, fields_of, app_title="Library")
	snapshot = {k: set(v) for k, v in fake.docs.items()}

	fake.denied = {("Studio App", "write")}
	with pytest.raises(FakePermissionError):
		drafts.create_draft(plan)
	fake.denied = {("Studio Page", "create")}
	with pytest.raises(FakePermissionError):
		drafts.create_draft(plan)
	fake.denied = set()

	fake.docs["Studio App"]["library"].is_standard = 1
	with pytest.raises(ContractError, match="file-backed"):
		drafts.create_draft(plan)
	fake.docs["Studio App"]["library"].is_standard = 0

	assert {k: set(v) for k, v in fake.docs.items()} == snapshot


def test_not_owned_hand_built_app_is_refused(fake):
	fake.docs["Studio App"] = {"crm": Doc(doctype="Studio App", name="crm", app_name="crm", route="crm", owner="other@example.com", is_standard=0, app_title="CRM", creation="1", _fake=fake)}
	plan = archetypes.build_plan({**DUE, "app": "crm"}, fields_of, app_title="CRM")
	with pytest.raises(ContractError, match="created or that were built"):
		drafts.create_draft(plan)
	assert "Studio Page" not in fake.docs
	fake.docs["Studio App"]["crm"].owner = fake.session.user  # the caller's own hand-built app is fine
	result = drafts.create_draft(plan)
	assert result["mode"] == "add_pages"


def test_route_and_title_conflicts_are_refused(fake):
	create_library(fake)
	with pytest.raises(ContractError, match="already used"):
		drafts.create_draft(archetypes.build_plan({**DUE, "route": "/"}, fields_of, app_title="Library"))
	with pytest.raises(ContractError, match="title"):
		drafts.create_draft(archetypes.build_plan({**DUE, "title": "Open loans"}, fields_of, app_title="Library"))


def test_redefining_an_existing_action_is_refused_but_reuse_is_fine(fake):
	create_library(fake)
	same = {**DUE, "archetype": "work_queue", "title": "Returned list", "route": "/returned", "primary_action": HOME["primary_action"], "group_by": "status"}
	drafts.create_draft(archetypes.build_plan(same, fields_of, app_title="Library"))  # identical set_status_returned
	other = {**DUE, "archetype": "work_queue", "title": "Another list", "route": "/another", "primary_action": {"kind": "set_field", "field": "status", "to": "Returned", "label": "Different"}}
	with pytest.raises(ContractError, match="already defined differently"):
		drafts.create_draft(archetypes.build_plan(other, fields_of, app_title="Library"))


def test_route_only_clash_with_another_app_is_not_treated_as_existing(fake):
	fake.docs["Studio App"] = {"x": Doc(doctype="Studio App", name="x", app_name="x", route="library", owner="u", is_standard=0, creation="1", _fake=fake)}
	with pytest.raises(ContractError, match="already uses this name or route"):
		drafts.create_draft(archetypes.build_plan(HOME, fields_of))


def test_new_app_still_refuses_duplicate_slug_only_via_existing_path(fake):
	create_library(fake)
	again = archetypes.build_plan(HOME, fields_of)  # same slug, has "/" which now conflicts as a page route
	with pytest.raises(ContractError, match="already used"):
		drafts.create_draft(again)
