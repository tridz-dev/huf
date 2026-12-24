"""An in-memory Frappe and stand-ins for the design and section modules, for the Builder engine tests."""

import copy
import datetime
import json
from types import SimpleNamespace

from huf.ai.deskai import builder_authoring as package
from huf.ai.deskai import quality
from huf.ai.deskai.builder_authoring import archetypes, availability, service, validator
from huf.ai.deskai.builder_authoring.data import fields, source
from huf.ai.deskai.builder_authoring.store import drafts, preview, provenance, publish, source_access

MODULES = (archetypes, availability, service, validator, fields, source, drafts, preview, provenance, publish, source_access)
PAGE = "Builder Page"
SETTINGS = "Builder Settings"


class FakePermissionError(Exception):
	pass


class Row(dict):
	__getattr__ = dict.get


class Doc:
	"""Attribute access over one stored row; save() refuses a stale copy like Frappe does."""

	def __init__(self, fake, values):
		self.__dict__["_fake"], self.__dict__["_v"] = fake, dict(values)

	def __getattr__(self, name):
		if name.startswith("__"):
			raise AttributeError(name)
		if name not in self._v and name == "get_preview_html":
			raise AttributeError(name)
		return self._v.get(name)

	def __setattr__(self, name, value):
		if callable(value):
			self.__dict__[name] = value
		else:
			self._v[name] = value

	def get(self, name, default=None):
		return self._v.get(name, default)

	def insert(self, ignore_permissions=False):
		fake, doctype = self._fake, self._v["doctype"]
		fake.writes.append(("insert", doctype, ignore_permissions))
		if not ignore_permissions and not fake.has_permission(doctype, "create"):
			raise FakePermissionError(doctype)
		fake.count += 1
		name = self._v.get("spec_key") or f"page-{fake.count:08d}"
		self._v.update(name=name, owner=fake.session.user, creation=fake.stamp(), modified=fake.stamp())
		if doctype == PAGE:
			self._v.setdefault("blocks", "[]")
			self._v["dynamic_route"] = int(":" in self._v["route"])
		if fake.tamper:
			fake.tamper(self._v)
		fake.tables.setdefault(doctype, {})[name] = dict(self._v)
		return self

	def save(self):
		fake, doctype, name = self._fake, self._v["doctype"], self._v["name"]
		fake.writes.append(("save", doctype, False))
		if not fake.has_permission(doctype, "write"):
			raise FakePermissionError(doctype)
		if str(fake.tables[doctype][name]["modified"]) != str(self._v["modified"]):
			raise RuntimeError("TimestampMismatchError")
		self._v["modified"] = fake.stamp()
		if fake.tamper:
			fake.tamper(self._v)
		fake.tables[doctype][name] = dict(self._v)
		return self

	def publish(self):
		self._v["published"] = 1
		if self._v.get("draft_blocks"):
			self._v["blocks"], self._v["draft_blocks"] = self._v["draft_blocks"], None
		self.save()
		self.claim_site_root()

	def claim_site_root(self):
		"""As Builder does it: the only live page of a site without a home page becomes the home page."""
		live = [p for p in self._fake.tables[PAGE].values() if p.get("published") and p["name"] != self.name]
		settings = self._fake.tables[SETTINGS][SETTINGS]
		if not live and not settings.get("home_page"):
			settings["home_page"] = self.route


class FakeFrappe:
	PermissionError = FakePermissionError
	_dict = Row

	def __init__(self):
		self.session = SimpleNamespace(user="editor@example.com")
		self.conf, self.local = {}, SimpleNamespace(request=None, form_dict={})
		self.tables, self.metas, self.denied, self.writes, self.hooks = {}, {}, set(), [], {}
		self.apps, self.count, self.tamper, self.attrs = ["frappe", "builder", "huf"], 0, None, {}
		self.clock = datetime.datetime(2026, 1, 1, 9, 0, 0)
		self.saved = {}
		self.utils = SimpleNamespace(get_url=lambda path="": f"https://site.test{path}")
		self.db = SimpleNamespace(
			exists=self.exists, get_value=self.get_value, savepoint=self.savepoint, rollback=self.rollback,
			get_single_value=lambda doctype, field: self.tables.get(doctype, {}).get(doctype, {}).get(field),
			count=lambda doctype, filters=None: len(self.get_all(doctype, filters=filters)),
		)
		page_fields = [
			"page_title", "route", "blocks", "draft_blocks", "page_data_script", "published", "meta_description",
		]  # fmt: skip
		self.add_meta(PAGE, "Builder", [(name, "Data") for name in page_fields])
		self.add_meta("Huf Studio Action Spec", "Huf", [])
		self.add_meta("Web Page", "Website", [])
		self.add_rows(SETTINGS, [{"name": SETTINGS, "modified": self.stamp()}])
		self.add_meta("Web Form", "Website", [])

	def stamp(self):
		self.clock += datetime.timedelta(seconds=1, microseconds=7)
		return self.clock

	def add_meta(self, doctype, module, rows, **flags):
		made = []
		for row in rows:
			name, kind, *more = row
			made.append(Row(fieldname=name, label=name.replace("_", " ").capitalize(), fieldtype=kind, **(more[0] if more else {})))
		self.metas[doctype] = Row(module=module, fields=made, has_field=lambda f: any(r.fieldname == f for r in made), **flags)
		self.tables.setdefault("DocType", {})[doctype] = {"name": doctype, "module": module, "custom": 0, "istable": 0, "issingle": 0, **flags}

	def add_rows(self, doctype, rows):
		self.tables.setdefault(doctype, {}).update({row["name"]: dict(row, doctype=doctype) for row in rows})

	def get_installed_apps(self):
		return self.apps

	def get_hooks(self, name):
		return self.hooks.get(name, [])

	def get_meta(self, doctype):
		return self.metas[doctype]

	def has_permission(self, doctype, ptype="read", doc=None, **_):
		return (doctype, ptype) not in self.denied

	def parse_json(self, value):
		return json.loads(value) if isinstance(value, str) else value

	def get_attr(self, path):
		if path not in self.attrs:
			raise ImportError(path)
		return self.attrs[path]

	def exists(self, doctype, key):
		if isinstance(key, dict):
			return bool(self.get_all(doctype, filters=key))
		return key if key in self.tables.get(doctype, {}) else None

	def get_value(self, doctype, key, field, as_dict=False, **_):
		rows = self.get_all(doctype, filters=key) if isinstance(key, dict) else [self.tables.get(doctype, {}).get(key)]
		if not rows or rows[0] is None:
			return None
		return Row({f: rows[0].get(f) for f in field}) if as_dict else rows[0].get(field)

	def get_all(self, doctype, filters=None, fields=None, pluck=None, limit=None, limit_page_length=None, order_by=None, **_):
		conditions = [[k, *(v if isinstance(v, list) else ["=", v])] for k, v in filters.items()] if isinstance(filters, dict) else filters or []
		rows = [Row(r) for r in self.tables.get(doctype, {}).values() if all(_match(r, *c) for c in conditions)]
		if order_by:
			name, direction = order_by.split(",")[0].split()
			rows.sort(key=lambda r: str(r.get(name)), reverse=direction == "desc")
		rows = rows[: limit or limit_page_length or None]
		return [r.get(pluck) for r in rows] if pluck else rows

	def get_list(self, doctype, **kw):
		if not self.has_permission(doctype, "read"):
			raise FakePermissionError(doctype)
		return self.get_all(doctype, **kw)

	def get_doc(self, first, name=None, **_):
		if isinstance(first, dict):
			return Doc(self, first)
		return Doc(self, copy.deepcopy(self.tables[first][name]))

	def delete_doc(self, doctype, name, **_):
		self.writes.append(("delete", doctype, True))
		del self.tables[doctype][name]

	def savepoint(self, name):
		self.saved[name] = copy.deepcopy(self.tables)

	def rollback(self, save_point=None):
		self.tables = self.saved[save_point]


def _match(row, field, op, value):
	got = row.get(field)
	return {
		"=": lambda: (got or 0) == (value or 0),
		"!=": lambda: got != value,
		"in": lambda: got in value,
		"not in": lambda: got not in value,
		"like": lambda: value.strip("%").lower() in str(got or "").lower(),
		">": lambda: got is not None and got > value,
		"is": lambda: bool(got) == (value == "set"),
	}[op]()


# ---------------------------------------------------------------- stand-ins for the design and section modules
class Look:
	def tone(self, name="paper"):
		return {"bg": "#FFFFFF", "fg": "#111111", "muted": "#555555", "line": "#DDDDDD"}

	def font(self, role="body"):
		return "Inter"


def _validate_design(raw, error, default=None):
	spec = {"palette": "ink", **(default or {})}
	for key, value in (raw or {}).items():
		if key != "palette" or value not in ("ink", "forest"):
			error(f"design.{key}", "bad_choice", f"{value!r} is not allowed.", allowed=["ink", "forest"])
		else:
			spec[key] = value
	return spec


DESIGN = SimpleNamespace(
	validate_design=_validate_design, resolve=lambda spec=None: Look(), catalog=lambda: {"palette": ["ink", "forest"]},
	from_tree=lambda tree, tokens=None: Look(),
)


class Section:
	"""Section module: a heading, plus what the bound kinds need."""

	VARIANTS = ("plain", "wide")
	SLOTS = {"heading": "text"}  # noqa: RUF012

	def __init__(self, kind):
		self.KIND = kind

	def validate(self, raw, ctx):
		if raw.get("heading") is not None and not isinstance(raw["heading"], str):
			ctx.error(f"{ctx.path}.heading", "bad_text", "must be text.")
		return {**raw, "variant": "plain"}

	def compile(self, sec, ctx):
		path = sec["id"]
		tag = "h1" if self.KIND in ("hero", "page_header", "record_header") else "h2"

		def bind(key, prop="innerHTML", kind="key"):
			return {"key": key, "type": kind, "property": prop, "comesFrom": "dataScript"}

		text = sec.get("heading") or sec.get("brand") or sec.get("body") or self.KIND
		head = ctx.block(f"{path}/heading", tag, innerHTML=str(text), baseStyles={"color": "#111111"})
		inside = [ctx.block(f"{path}/link", "a", attributes={"href": "/x"}, innerHTML="Go")]
		if self.KIND == "record_header":
			head["dynamicValues"] = [bind("record.title")]
		if sec.get("count_label"):
			inside.append(ctx.block(f"{path}/count", "p", dynamicValues=[bind(ctx.source["count_text"])]))
		if self.KIND == "collection":
			card = ctx.block(f"{path}/card", "a", attributes={"href": "/"}, dynamicValues=[bind("url", "href", "attribute"), bind("title")])
			inside = [ctx.block(f"{path}/list", "div", isRepeaterBlock=True, dataKey={"key": "records", "comesFrom": "dataScript"}, children=[card])]
		return ctx.block(
			path, "section", children=[head, ctx.block(f"{path}/box", "div", children=inside)],
			customAttributes={"id": path, "data-section": f"{self.KIND}:plain"}, blockName=self.KIND,
		)  # fmt: skip


KINDS = (
	"nav footer hero page_header statement features showcase steps stats quotes collection record_header record_body "
	"facts pricing faq team timeline contact_facts form_link rich_text cta media not_found"
).split()
REGISTRY = {kind: Section(kind) for kind in KINDS}
BOOK = [
	("title", "Data"),
	("author", "Data"),
	("price", "Currency"),
	("released", "Date"),
	("blurb", "Text Editor"),
	("notes", "Small Text"),
	("cover", "Attach Image"),
	("isbn", "Data", {"unique": 1}),
	("status", "Select", {"options": "Draft\nListed\nSold"}),
	("published", "Check"),
	("supplier_email", "Data"),
	("bank_account", "Data"),
	("cost", "Currency", {"permlevel": 1}),
	("pin", "Password"),
	("buyer", "Link", {"options": "User"}),
	("internal", "Data", {"hidden": 1}),
]


def install(monkeypatch, *, real_sections=False):
	"""A FakeFrappe with a Book DocType wired into the engine."""
	fake = FakeFrappe()
	fake.add_meta("Book", "Library", BOOK)
	fake.add_rows(
		"Book",
		[
			{"name": "B 1", "title": "Tides & <b>Bones</b>", "author": 'O"Neil', "published": 1, "status": "Listed", "price": 1200, "released": datetime.date(2024, 3, 9), "blurb": "<p>One</p><p>Two &amp; <script>x</script></p>", "cover": "/files/a.jpg"},
			{"name": "B2", "title": "Hidden", "author": "Z", "published": 0, "status": "Draft"},
		],
	)  # fmt: skip
	for module in MODULES:
		monkeypatch.setattr(module, "frappe", fake)
	monkeypatch.setattr(fields, "sees_every_record", lambda doctype: doctype not in fake.conf.get("partial", ()))
	if not real_sections:
		monkeypatch.setitem(__import__("sys").modules, f"{package.__name__}.design", DESIGN)
		monkeypatch.setattr(package, "design", DESIGN, raising=False)
		monkeypatch.setattr(validator, "registry", lambda: REGISTRY)
		checks = SimpleNamespace(check_page=lambda blocks, route="", meta=None: [])
		monkeypatch.setitem(__import__("sys").modules, f"{quality.__name__}.builder_checks", checks)
		monkeypatch.setattr(quality, "builder_checks", checks, raising=False)
	return fake


SOURCE = {
	"doctype": "Book",
	"fields": {"title": "title", "meta": ["author", "price", "released"], "image": "cover", "summary": "blurb"},
	"public_filter": {"published": 1},
	"order_by": "title asc",
	"detail_route": "books/:book",
}


def listing(**changes):
	return {"route": "books", "title": "Catalogue", "archetype": "listing", "content": {"brand": "Library"}, "source": copy.deepcopy(SOURCE), **changes}


def detail(**changes):
	source = {key: copy.deepcopy(SOURCE[key]) for key in ("doctype", "fields", "public_filter")}
	source["fields"]["facts"] = ["isbn"]
	return {"route": "books/:book", "title": "Book", "archetype": "detail", "content": {"brand": "Library"}, "source": source, **changes}
