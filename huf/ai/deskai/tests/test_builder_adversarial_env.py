"""In-memory site used by the adversarial Builder suites, plus checks of the site itself.

The service is tested against the behaviour its callers rely on (rows, permissions, stored drafts),
so this stands in for ``frappe`` at the document level and logs every write with its user and flags.
"""

# ruff: noqa: S101, TRY003

from __future__ import annotations

import copy
import json
import re
import sys
import traceback
from contextlib import contextmanager
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import frappe
import pytest

from huf.ai.deskai.tests.test_builder_adversarial_schema import (
	SCHEMA,
	SINGLES,
	D,
	Duplicate,
	Invalid,
	Missing,
	Perm,
	Stale,
	match,
	site_meta,
)

SITE_USER = "editor@example.com"
READER = "reader@example.com"
PATCHED = (
	"huf.ai.deskai.builder_authoring",
	"huf.ai.deskai.quality.builder",
	"huf.ai.external",
	"huf.ai.tool_confirmation",
)


class Site:
	"""Tables, the caller and the write log."""

	def __init__(self):
		self.user = SITE_USER
		self.roles = {SITE_USER: ["Website Manager", "Desk User"], READER: ["Desk User"], "Guest": ["Guest"]}
		self.clock = datetime(2026, 1, 1, 9)
		self.tables: dict[str, dict[str, D]] = {dt: {} for dt in SCHEMA}
		self.writes: list[tuple] = []
		self.points: dict[str, dict] = {}
		self.commits = 0
		self.serial = 100
		self.fail_on = None  # callable(doc, action) that may raise, to simulate a save that dies midway
		self.set_user_calls = []
		self.match_conditions = {}  # doctype -> SQL that hides rows from this caller
		self.cache = {}
		self.hooks = {}
		for i, (title, pub) in enumerate([("Alpha", 1), ("Beta", 1), ("UNPUBLISHED-SECRET", 0)], 1):
			self.put("Book", f"BK-{i}", title=title, author="A. Writer", published=pub, cost_price=9999,
				summary="<p>ok</p>", blurb="plain", image="/files/a.png", route=f"b-{i}", price=5)  # fmt: skip
		self.put("Builder Settings", "Builder Settings")
		self.put("Hidden Ledger", "HL-1", title="hidden", published=1)
		self.put("Web Form", "contact-us", title="Contact", route="contact-us", published=1)
		self.put("Web Form", "draft-form", title="Draft", route="draft-form", published=0)

	def tick(self):
		self.clock += timedelta(seconds=1)
		return self.clock

	def put(self, doctype, name, **values):
		row = D(
			doctype=doctype,
			name=name,
			owner=self.user,
			creation=self.clock,
			modified=self.tick(),
			docstatus=0,
		)
		row.update({df.fieldname: 0 for df in SCHEMA.get(doctype, ()) if df.fieldtype == "Check"})
		row.update(values)
		self.tables.setdefault(doctype, {})[name] = row
		return row

	def snapshot(self):
		return copy.deepcopy(self.tables)

	# ---- permissions: website roles own Builder; everyone on Desk reads Book
	def can(self, doctype, ptype="read", user=None):
		user = user or self.user
		if user == "Administrator":
			return True
		roles = self.roles.get(user, [])
		if doctype == "Hidden Ledger":
			return False
		if doctype in ("Builder Page", "Builder Settings", "Web Page", "Web Form"):
			return bool({"Website Manager", "System Manager"} & set(roles))
		return ptype in ("read", "select") and "Desk User" in roles


class Doc(D):
	def __init__(self, site, row, new=False):
		super().__init__(copy.deepcopy(dict(row)))
		object.__setattr__(self, "site", site)
		object.__setattr__(self, "_new", new)
		object.__setattr__(self, "flags", D())
		object.__setattr__(self, "meta", site_meta(self["doctype"]) if self["doctype"] in SCHEMA else None)

	def __getattribute__(self, key):
		if key in ("site", "_new", "flags", "meta"):
			return object.__getattribute__(self, key)
		return super().__getattribute__(key)

	def is_new(self):
		return self._new

	def set(self, key, value):
		self[key] = value

	def append(self, key, value=None):
		self[key] = [*(self.get(key) or []), D(value or {})]
		return self[key][-1]

	def as_dict(self, **_kw):
		return D(copy.deepcopy(dict(self)))

	def has_permission(self, ptype="read", **_kw):
		return self.site.can(self["doctype"], ptype)

	def check_permission(self, ptype="read"):
		if not self.flags.ignore_permissions and not self.has_permission(ptype):
			raise Perm(f"no {ptype}")

	def _store(self, action, ignore_permissions):
		ignore = bool(ignore_permissions or self.flags.ignore_permissions)
		self.site.writes.append((action, self["doctype"], self.get("name"), self.site.user, ignore))
		if not ignore and not self.site.can(self["doctype"], "create" if action == "insert" else "write"):
			raise Perm(action)
		if self.site.fail_on:
			self.site.fail_on(self, action)
		self["modified"] = self.site.tick()
		self.site.tables.setdefault(self["doctype"], {})[self["name"]] = D(copy.deepcopy(dict(self)))
		object.__setattr__(self, "_new", False)
		return self

	def insert(self, ignore_permissions=False, **_kw):
		self.site.serial += 1
		prefix = "page" if self["doctype"] == "Builder Page" else "row"
		self["name"] = self.get("name") or self.get("spec_key") or f"{prefix}-{self.site.serial:08x}"
		for df in SCHEMA.get(self["doctype"], ()):
			if df.fieldtype == "Check":
				self[df.fieldname] = self.get(df.fieldname) or 0
		if self["doctype"] == "Builder Page":
			self["page_name"] = self.get("page_name") or self["name"]
		self["creation"] = self.site.clock
		self["owner"] = self.site.user
		return self._store("insert", ignore_permissions)

	def save(self, ignore_permissions=False, **_kw):
		if self._new:
			return self.insert(ignore_permissions)
		stored = self.site.tables[self["doctype"]].get(self["name"])
		if stored and str(stored["modified"]) != str(self["modified"]):
			raise Stale("document has been modified")
		return self._store("save", ignore_permissions)

	def db_set(self, key, value=None, **_kw):
		values = key if isinstance(key, dict) else {key: value}
		self.update(values)
		self.site.writes.append(("db_set", self["doctype"], self["name"], self.site.user, True))
		self.site.tables[self["doctype"]][self["name"]].update(copy.deepcopy(values))

	def reload(self):
		self.update(copy.deepcopy(self.site.tables[self["doctype"]][self["name"]]))
		return self

	def get_doc_before_save(self):
		return None

	def add_comment(self, *_a, **_kw):
		return None

	def publish(self, *_a, **_kw):
		"""As Builder does it: the draft becomes the live tree."""
		self.check_permission("write")
		if self.get("draft_blocks"):
			self["blocks"], self["draft_blocks"] = self["draft_blocks"], None
		self["published"] = 1
		self.save()
		self.claim_site_root()
		return self.get("route")

	def claim_site_root(self):
		"""As Builder does it: the only live page of a site without a home page becomes the home page."""
		live = [p for p in self.site.tables["Builder Page"].values() if p.get("published") and p["name"] != self["name"]]
		settings = self.site.tables["Builder Settings"]["Builder Settings"]
		if not live and not settings.get("home_page"):
			settings["home_page"] = self["route"]

	def __setattr__(self, key, value):
		if key == "claim_site_root":
			object.__setattr__(self, key, value)
		else:
			super().__setattr__(key, value)


class Callbacks(list):
	add = list.append

	def run(self):
		while self:
			self.pop(0)()


class DB:
	def __init__(self, site):
		self.site = site
		self.after_commit, self.after_rollback, self.before_commit = Callbacks(), Callbacks(), Callbacks()

	def _rows(self, doctype, filters=None, or_filters=None):
		if doctype == "DocType":
			names = [
				D(name=n, issingle=int(n in SINGLES), istable=0, module="Test", custom=0) for n in SCHEMA
			]
			return [r for r in names if match(r, filters)]
		if doctype not in self.site.tables:
			raise Missing(doctype)
		return [r for r in self.site.tables[doctype].values() if match(r, filters)]

	def get_all(self, doctype, filters=None, fields=None, order_by=None, limit=None, pluck=None, **kw):
		rows = self._rows(doctype, filters)
		wanted = [fields] if isinstance(fields, str) else (fields or ["name"])
		if order_by:
			key, _, way = str(order_by).split(",")[0].strip().replace("`", "").partition(" ")
			rows.sort(key=lambda r: str(r.get(key) or ""), reverse=way.strip().lower() == "desc")
		cap = limit or kw.get("limit_page_length") or kw.get("page_length")
		rows = rows[: int(cap)] if cap else rows
		if pluck:
			return [r.get(pluck) for r in rows]
		return [D(r) if "*" in wanted else D({f: r.get(f) for f in wanted}) for r in copy.deepcopy(rows)]

	def get_list(self, doctype, *a, **kw):
		if doctype != "DocType" and not kw.get("ignore_permissions") and not self.site.can(doctype):
			raise Perm(doctype)
		return self.get_all(doctype, *a, **kw)

	def get_value(self, doctype, filters=None, fieldname="name", as_dict=False, **_kw):
		if doctype in SINGLES:
			row = self.site.tables[doctype].get(doctype, D())
			return row.get(fieldname)
		rows = self._rows(doctype, filters)
		many = isinstance(fieldname, (list, tuple))
		if not rows:
			return None
		if as_dict:
			return D({f: rows[0].get(f) for f in (fieldname if many else [fieldname])})
		return tuple(rows[0].get(f) for f in fieldname) if many else rows[0].get(fieldname)

	def get_single_value(self, doctype, fieldname, **_kw):
		return self.site.tables.get(doctype, {}).get(doctype, D()).get(fieldname)

	def exists(self, doctype, filters=None, **_kw):
		if isinstance(doctype, dict):
			filters = {k: v for k, v in doctype.items() if k != "doctype"}
			doctype = doctype["doctype"]
		if doctype == "DocType" and isinstance(filters, str):
			return filters if filters in SCHEMA else None
		if doctype not in self.site.tables:
			return None
		rows = self._rows(doctype, filters)
		return rows[0]["name"] if rows else None

	def count(self, doctype, filters=None, **_kw):
		return len(self._rows(doctype, filters))

	def table_exists(self, doctype, *_a, **_kw):
		return doctype in SCHEMA

	def has_column(self, doctype, column):
		return column in site_meta(doctype).get_valid_columns()

	def get_table_columns(self, doctype):
		return site_meta(doctype).get_valid_columns()

	def set_value(self, doctype, name, fieldname, value=None, **_kw):
		values = fieldname if isinstance(fieldname, dict) else {fieldname: value}
		self.site.writes.append(("db_set", doctype, name, self.site.user, True))
		self.site.tables[doctype][name].update(copy.deepcopy(values))

	def savepoint(self, name="sp"):
		self.site.points[name] = self.site.snapshot()

	def release_savepoint(self, name):
		self.site.points.pop(name, None)

	def rollback(self, save_point=None, **_kw):
		if save_point and save_point in self.site.points:
			self.site.tables = copy.deepcopy(self.site.points[save_point])

	def commit(self):
		self.site.commits += 1
		self.after_commit.run()

	def finish_request(self):
		"""What the framework does when a POST returns normally."""
		self.after_commit.run()

	def escape(self, value, percent=True):
		return "'" + str(value).replace("'", "''") + "'"

	def sql(self, *_a, **_kw):
		raise AssertionError("raw SQL is not expected in the page service")


def _throw(message="", exc=None, *_a, **_kw):
	raise (exc if isinstance(exc, type) else Invalid)(message)


def _esc(value):
	text = str("" if value is None else value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
	return text.replace('"', "&quot;").replace("'", "&#39;")


UTILS = {
	"cint": lambda v=0, default=0: int(float(v)) if str(v or "").replace(".", "", 1).lstrip("-").isdigit() else default,
	"flt": lambda v=0, *_a: float(v or 0),
	"get_system_timezone": lambda: "UTC",
	"cstr": lambda v="", *_a: "" if v is None else str(v),
	"escape_html": _esc,
	"strip_html": lambda v: re.sub(r"<[^>]*>", "", str(v or "")),
	"strip_html_tags": lambda v: re.sub(r"<[^>]*>", "", str(v or "")),
	"sanitize_html": lambda v, *_a, **_k: v,
	"get_url": lambda path="", *_a, **_k: "https://site.test" + ("/" + str(path).lstrip("/") if path else ""),
	"get_datetime": lambda v=None: v if isinstance(v, datetime) or v is None else datetime.fromisoformat(str(v)),
	"add_to_date": lambda d, **k: d + timedelta(**{x: y for x, y in k.items() if x in ("seconds", "minutes", "hours", "days")}),
	"get_fullname": lambda u=None: u or "",
	"validate_url": lambda url, *_a, **_k: str(url).startswith(("http://", "https://")),
}  # fmt: skip


class Cache:
	"""Both the redis-style and the frappe-style calls, one dict."""

	def __init__(self, store):
		self.store = store

	def make_key(self, key, *_a, **_k):
		return key

	def get(self, key):
		return self.store.get(key)

	get_value = lambda self, key, *a, **k: self.store.get(key)  # noqa: E731

	def set(self, key, value, ex=None, nx=False, **_k):
		if nx and key in self.store:
			return None
		self.store[key] = value
		return True

	def set_value(self, key, value, *_a, **_k):
		self.store[key] = value

	def delete_value(self, key, *_a, **_k):
		for k in key if isinstance(key, (list, tuple)) else [key]:
			self.store.pop(k, None)

	delete = delete_value

	def incrby(self, key, by=1):
		self.store[key] = int(self.store.get(key) or 0) + by
		return self.store[key]

	incr = incrby

	def expire(self, *_a, **_k):
		return True

	def hget(self, key, field, *a, **k):
		return (self.store.get(key) or {}).get(field)

	def hset(self, key, field, value, *a, **k):
		self.store.setdefault(key, {})[field] = value

	def hdel(self, key, field, *a, **k):
		(self.store.get(key) or {}).pop(field, None)


class Session(SimpleNamespace):
	pass


def install(monkeypatch, site: Site):
	"""Point ``frappe`` (stub or real) and names already imported from it at ``site``."""
	db = DB(site)

	def get_doc(doctype, name=None, **kw):
		if isinstance(doctype, dict):
			return Doc(site, {"docstatus": 0, **doctype}, new=True)
		if name is None and kw:
			return Doc(site, {"doctype": doctype, **kw}, new=True)
		if doctype in SINGLES and name is None:
			name = doctype
			site.tables[doctype].setdefault(name, D(doctype=doctype, name=name, modified=site.clock))
		if isinstance(name, dict):
			name = db.exists(doctype, name)
		row = site.tables.get(doctype, {}).get(name)
		if row is None:
			raise Missing(f"{doctype} {name} not found")
		return Doc(site, row)

	def has_permission(doctype, ptype="read", doc=None, user=None, throw=False, **_kw):
		ok = site.can(doctype, ptype, user)
		if throw and not ok:
			raise Perm(doctype)
		return ok

	def delete_doc(doctype, name, **kw):
		site.writes.append(("delete", doctype, name, site.user, bool(kw.get("ignore_permissions"))))
		site.tables.get(doctype, {}).pop(name, None)

	def set_user(user):
		site.set_user_calls.append(user)
		site.user = user

	def only_for(roles, *_a, **_k):
		roles = [roles] if isinstance(roles, str) else roles
		if site.user != "Administrator" and not set(roles) & set(site.roles.get(site.user, [])):
			raise Perm("role")

	class _Session:
		user = property(lambda _s: site.user, lambda _s, v: set_user(v))
		sid = "sid"
		data = D()

	def get_list(doctype, *a, **k):
		return db.get_list(doctype, *a, **k)

	names = {
		"db": db, "session": _Session(), "get_doc": get_doc, "get_cached_doc": get_doc, "get_single": get_doc,
		"get_lazy_doc": get_doc, "delete_doc": delete_doc,
		"new_doc": lambda dt, **kw: Doc(site, {"doctype": dt, "docstatus": 0, **kw}, new=True),
		"get_meta": lambda dt, *a, **k: site_meta(dt), "get_all": db.get_all, "get_list": get_list,
		"get_cached_value": db.get_value, "get_value": db.get_value, "has_permission": has_permission,
		"only_for": only_for, "throw": _throw, "set_user": set_user, "_": lambda m, *a, **k: m,
		"PermissionError": Perm, "DoesNotExistError": Missing, "ValidationError": Invalid,
		"DuplicateEntryError": Duplicate, "UniqueValidationError": Duplicate, "TimestampMismatchError": Stale,
		"get_roles": lambda user=None: site.roles.get(user or site.user, []), "_dict": D, "conf": D(),
		"local": SimpleNamespace(site="site.test", flags=D(), form_dict=D(), response=D(), lang="en", conf=D(encryption_key="test-key")),
		"flags": D(), "cache": Cache(site.cache), "get_installed_apps": lambda *a, **k: ["frappe", "builder", "huf"],
		"get_hooks": lambda *a, **k: site.hooks, "log_error": lambda *a, **k: print("log_error", traceback.format_exc()), "logger": lambda *a, **k: MagicMock(),
		"parse_json": lambda v: json.loads(v) if isinstance(v, str) else v, "request": None, "form_dict": D(),
		"as_json": lambda v, **k: json.dumps(v, default=str), "generate_hash": lambda *a, **k: "f" * int(k.get("length") or 10),
		"scrub": lambda t: str(t).replace(" ", "_").replace("-", "_").lower(), "get_request_header": lambda *a, **k: None,
		"get_attr": lambda path: (_ for _ in ()).throw(ImportError(path)), "get_module": lambda path: (_ for _ in ()).throw(ImportError(path)),
		"publish_realtime": lambda *a, **k: None, "enqueue": lambda *a, **k: None, "clear_cache": lambda *a, **k: None,
	}  # fmt: skip
	reports = SimpleNamespace(
		build_match_conditions=lambda doctype, *a, **k: site.match_conditions.get(doctype, "")
	)
	monkeypatch.setitem(sys.modules, "frappe.desk.reportview", reports)
	utils = {
		**UTILS,
		"now_datetime": lambda: site.clock,
		"now": lambda: str(site.clock),
		"nowdate": lambda: str(site.clock.date()),
	}
	for key, value in names.items():
		monkeypatch.setattr(frappe, key, value, raising=False)
	for key, value in utils.items():
		monkeypatch.setattr(frappe.utils, key, value, raising=False)
	for name, module in list(sys.modules.items()):
		if module is None or not name.startswith(PATCHED):
			continue
		for key, current in list(vars(module).items()):
			if key in names or key in utils:
				if isinstance(current, MagicMock) or (callable(current) and key in ("_", *utils)):
					monkeypatch.setattr(module, key, names.get(key, utils.get(key)))
	return site


@contextmanager
def unchanged(site: Site):
	before = json.dumps(site.tables, default=str, sort_keys=True)
	yield
	assert json.dumps(site.tables, default=str, sort_keys=True) == before, "a refused call left rows behind"


@pytest.fixture
def site(monkeypatch):
	return install(monkeypatch, Site())


# ------------------------------------------------------------------ the stand-in itself
def test_stale_and_unpermitted_saves_fail_in_the_stand_in(site):
	doc = frappe.get_doc({"doctype": "Builder Page", "route": "x"}).insert()
	other = frappe.get_doc("Builder Page", doc.name)
	other.save()
	with pytest.raises(Stale):
		doc.save()
	site.user = READER
	with pytest.raises(Perm):
		other.save()
