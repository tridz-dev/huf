# ruff: noqa: TRY003
"""A small in-memory Frappe site with transactions, so that the page tools run through the real engine.

``installed()`` puts it in place of ``frappe`` and imports ``huf`` afresh on top of it: the dispatcher, the tools,
the Studio compiler and the approval code under test are the shipped ones. Only Frappe and Builder are faked. An
attribute the fake does not know raises, so new framework calls cannot pass silently.
"""

from __future__ import annotations

import copy
import importlib.abc
import importlib.machinery
import json
import sys
import traceback
import types
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

ADMIN, STAFF = "manager@example.com", "staff@example.com"
FIELDS = {
	"Service Request": [
		("subject", "Data", "", 1), ("customer", "Link", "Customer", 1), ("status", "Select", "Open\nWaiting\nClosed", 0),
		("priority", "Select", "Low\nHigh", 0), ("due_date", "Date", "", 0), ("internal_note", "Small Text", "", 0),
	],
	"Customer": [("customer_name", "Data", "", 1)],
}  # fmt: skip


class ValidationError(Exception):
	pass


class PermissionError_(Exception):
	pass


class DoesNotExistError(ValidationError):
	pass


class TimestampMismatchError(ValidationError):
	pass


class Row(dict):
	def __getattr__(self, key):
		if key.startswith("__"):
			raise AttributeError(key)
		return self.get(key)

	def __missing__(self, key):  # a column that was never set reads as NULL
		return None


class Cache:
	def __init__(self):
		self.store = {}

	def make_key(self, key):
		return f"site|{key}"

	def get(self, key):
		return self.store.get(key)

	def set(self, key, value, ex=None, nx=False):
		if nx and key in self.store:
			return None
		self.store[key] = value
		return True

	def incr(self, key):
		self.store[key] = int(self.store.get(key, 0)) + 1
		return self.store[key]

	def expire(self, key, seconds):
		return True

	def delete(self, key):
		self.store.pop(key, None)

	get_value, delete_value = get, delete

	def set_value(self, key, value, expires_in_sec=None):
		self.store[key] = value


class Queue:
	def __init__(self):
		self.items = []

	def add(self, fn):
		self.items.append(fn)

	def run(self):
		items, self.items = self.items, []
		for fn in items:
			fn()


class DB:
	def __init__(self, site):
		self.site, self.tables, self.points = site, {}, {}
		self.after_commit, self.after_rollback = Queue(), Queue()
		self.committed = {}
		self.value_cache = {}

	def rows(self, doctype):
		return self.tables.setdefault(doctype, {})

	def savepoint(self, name):
		self.points[name] = copy.deepcopy(self.tables)

	def commit(self):
		self.points, self.committed = {}, copy.deepcopy(self.tables)
		self.after_rollback.items = []
		self.after_commit.run()

	def rollback(self, save_point=None):
		if save_point:
			self.tables = self.points.pop(save_point)  # KeyError: the savepoint is gone, as in MariaDB
			return
		self.tables = copy.deepcopy(self.committed)
		self.after_commit.items = []
		self.after_rollback.run()

	def match(self, doctype, filters):
		def fits(row):
			for key, want in (filters or {}).items():
				op, value = want if isinstance(want, list | tuple) else ("=", want)
				have = row.get(key)
				ok = {
					"=": lambda h, v: h == v, "!=": lambda h, v: h != v, "in": lambda h, v: h in v, ">": lambda h, v: h > v,
					"like": lambda h, v: str(h or "").startswith(v.rstrip("%")),
				}[op](have, value)  # fmt: skip
				if not ok:
					return False
			return True

		return [Row(row) for row in self.rows(doctype).values() if fits(row)]

	def exists(self, doctype, name=None):
		if doctype == "DocType":
			return name if name in self.site.doctypes else None
		found = self.match(doctype, name) if isinstance(name, dict) else [r for n, r in self.rows(doctype).items() if n == name]
		return found[0]["name"] if found else None

	def get_value(self, doctype, filters, fields="name", as_dict=False, for_update=False, **_):
		found = self.match(doctype, filters if isinstance(filters, dict) else {"name": filters})
		if not found:
			return None
		if isinstance(fields, str):
			return found[0].get(fields)
		picked = Row({f: found[0].get(f) for f in fields})
		return picked if as_dict else tuple(picked.values())

	def set_value(self, doctype, name, field, value=None, update_modified=True):
		self.rows(doctype)[name].update(field if isinstance(field, dict) else {field: value})


class Doc:
	def __init__(self, site, values):
		self.__dict__.update(site=site, values={k: v for k, v in values.items()})

	def __getattr__(self, key):
		if key.startswith("__"):
			raise AttributeError(key)
		return self.values.get(key)

	def __setattr__(self, key, value):
		self.values[key] = value

	def get(self, key, default=None):
		value = self.values.get(key)
		return default if value is None else value

	def has_permission(self, ptype="read"):
		return self.site.has_permission(self.doctype, ptype, doc=self)

	def check_permission(self, ptype="read"):
		if not self.has_permission(ptype):
			raise PermissionError_(ptype)

	def insert(self, ignore_permissions=False):
		if not ignore_permissions:
			self.site.has_permission(self.doctype, "create", throw=True)
		if self.site.fail_on == self.doctype and self.page_title == self.site.fail_title:
			raise RuntimeError("disk full")
		self.site.counter += 1
		names = {"Studio App": self.app_name, "Huf Studio Action Spec": self.spec_key}
		self.values.setdefault("name", names.get(self.doctype) or f"{self.doctype.lower().replace(' ', '-')}-{self.site.counter}")
		if self.doctype == "Studio Page":
			self.values["resources"] = [Row(r) for r in self.values.get("resources") or []]
			self.values["variables"] = [Row(v) for v in self.values.get("variables") or []]
		self.values.update(owner=self.site.session.user, creation=self.site.tick())
		return self._write()

	def save(self, ignore_permissions=False):
		if not ignore_permissions:
			self.check_permission("write")
		return self._write()

	def _write(self):
		self.values["modified"] = self.site.tick()
		self.site.db.rows(self.doctype)[self.name] = copy.deepcopy(self.values)
		return self

	# the Studio Page controller, as far as the engine uses it
	def reject_if_stale(self, known_modified):
		if known_modified and str(known_modified) != str(self.modified):
			raise TimestampMismatchError("changed")

	def save_draft(self, blocks, known_modified=None):
		self.reject_if_stale(known_modified)
		self.draft_blocks = blocks
		self.save()
		return self.modified

	def publish(self, known_modified=None):
		self.reject_if_stale(known_modified)
		self.values.update(published=1, blocks=self.draft_blocks or self.blocks, draft_blocks=None)
		self.save()
		return {"unresolved_variants": []}


class Site(types.ModuleType):
	"""The ``frappe`` module of the fake site."""

	ValidationError, PermissionError = ValidationError, PermissionError_
	DoesNotExistError, TimestampMismatchError = DoesNotExistError, TimestampMismatchError
	AuthenticationError = PermissionError_
	QueryDeadlockError = QueryTimeoutError = TimestampMismatchError

	def __init__(self):
		super().__init__("frappe")
		self.__path__ = []
		self.reset()

	def reset(self):
		self.now, self.counter = datetime(2026, 5, 1, 9, 0, 0), 0
		self.conf, self.cache, self.db = {"huf_mcp_page_authoring": 1}, Cache(), DB(self)
		self.session = SimpleNamespace(user=ADMIN)
		self.local = SimpleNamespace(site="test", form_dict={}, session=self.session)
		self.request, self.headers = None, {}
		self.roles = {ADMIN: ["System Manager"], STAFF: ["Studio User"]}
		self.denied, self.logged, self.queued, self.events = set(), [], [], []
		self.fail_on = self.fail_title = None
		self.doctypes = {*FIELDS, "Studio App", "Studio Page", "Studio Page Resource", "Studio Component"}
		self.flags = Row()
		self.form_dict = Row()

	def tick(self):
		self.now += timedelta(seconds=1)
		return self.now

	# decorators and messages
	def whitelist(self, *args, **kwargs):
		return args[0] if args and callable(args[0]) else (lambda fn: fn)

	def request_cache(self, fn):
		return fn

	def _(self, text, *args):
		return text

	def throw(self, message, exc=ValidationError, **_):
		raise exc(message)

	def as_json(self, value, **_):
		return json.dumps(value, default=str)

	def log_error(self, message=None, title=None, **_):
		self.logged.append(title or message)
		traceback.print_exc()  # shown by pytest when the test fails

	def logger(self, *args, **kwargs):
		return SimpleNamespace(isEnabledFor=lambda level: True, info=lambda line: self.events.append(json.loads(line)))

	def enqueue(self, method, **kwargs):
		self.queued.append((method, kwargs))

	def publish_realtime(self, **kwargs):
		return None

	def get_request_header(self, key, default=None):
		return self.headers.get(key, default)

	# users
	def set_user(self, user):
		self.session.user = user

	def get_roles(self, user=None):
		return self.roles.get(user or self.session.user, [])

	def has_permission(self, doctype, ptype="read", doc=None, throw=False, user=None):
		allowed = bool(self.get_roles()) and (self.session.user, doctype, ptype) not in self.denied
		if throw and not allowed:
			raise PermissionError_(f"{ptype} {doctype}")
		return allowed

	# documents
	def get_doc(self, doctype, name=None, for_update=False):
		if isinstance(doctype, dict):
			return Doc(self, doctype)
		row = self.db.rows(doctype).get(name)
		if row is None:
			raise DoesNotExistError(name)
		return Doc(self, copy.deepcopy(row))

	def delete_doc(self, doctype, name, **_):
		self.db.rows(doctype).pop(name, None)

	def get_all(self, doctype, filters=None, fields=None, pluck=None, **_):
		if doctype == "DocType":
			return [Row(name=n, module="Support", custom=0) for n in FIELDS if n in filters["name"][1]]
		rows = self.db.match(doctype, filters)
		return [r.get(pluck) for r in rows] if pluck else rows

	def get_list(self, doctype, filters=None, fields=None, **_):
		self.has_permission(doctype, "read", throw=True)
		return self.get_all(doctype, {} if doctype in FIELDS else filters)

	def get_meta(self, doctype):
		fields = [
			SimpleNamespace(fieldname=n, fieldtype=t, options=o, reqd=r, label=n.replace("_", " ").capitalize(), read_only=0, default=None)
			for n, t, o, r in FIELDS.get(doctype, [])
		]
		title = "customer_name" if doctype == "Customer" else None
		return SimpleNamespace(
			fields=fields, istable=0, issingle=0, title_field=title, get={"title_field": title}.get,
			get_field=lambda name: next((f for f in fields if f.fieldname == name), None),
			has_field=lambda name: any(f.fieldname == name for f in fields),
		)  # fmt: skip


class _Finder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
	"""Any other ``frappe.x`` module: importable, inert."""

	def find_spec(self, name, path, target=None):
		return importlib.machinery.ModuleSpec(name, self, is_package=True) if name.startswith("frappe.") else None

	def create_module(self, spec):
		module = MagicMock(name=spec.name)
		module.__path__, module.__spec__, module.__name__ = [], spec, spec.name
		return module

	def exec_module(self, module):
		return None


def _module(name, **values):
	module = types.ModuleType(name)
	module.__path__ = []
	module.__dict__.update(values)
	return module


def _parse(value):
	return datetime.fromisoformat(value) if isinstance(value, str) else value


@contextmanager
def installed():
	site = Site()
	page_module = "frappe.studio.doctype.studio_page.studio_page"
	utils = _module(
		"frappe.utils",
		now_datetime=lambda: site.now,
		get_datetime=_parse,
		add_to_date=lambda value=None, **by: (_parse(value) or site.now) + timedelta(**by),
		get_url=lambda path="": f"https://site.test{path}",
		get_system_timezone=lambda: "UTC",
		cint=lambda value=0: int(value or 0),
	)
	site.utils = utils
	fakes = {
		"frappe": site,
		"frappe.utils": utils,
		"frappe.utils.password": _module("frappe.utils.password", get_encryption_key=lambda: "key"),
		"frappe.model": _module("frappe.model", get_permitted_fields=lambda dt: [f[0] for f in FIELDS.get(dt, [])]),
		"frappe.permissions": _module("frappe.permissions", get_doctypes_with_read=lambda: list(FIELDS)),
		"frappe.studio.build": _module("frappe.studio.build", can_build_bundle=lambda: True),
		page_module: _module(page_module, StudioPage=Doc, get_app_page=lambda app, page, cached=True: site.get_doc("Studio Page", page)),
	}
	try:
		import pytz
	except ImportError:  # it comes with Frappe
		zone = SimpleNamespace(localize=lambda value: value.replace(tzinfo=timezone.utc))
		sys.modules["pytz"] = _module("pytz", utc=timezone.utc, timezone=lambda name: zone)
	saved = {name: module for name, module in sys.modules.items() if name.split(".")[0] in ("huf", "frappe")}
	for name in saved:
		del sys.modules[name]
	sys.modules.update(fakes)
	finder = _Finder()
	sys.meta_path.insert(0, finder)
	try:
		yield site
	finally:
		sys.meta_path.remove(finder)
		for name in [n for n in sys.modules if n.split(".")[0] in ("huf", "frappe")]:
			del sys.modules[name]
		sys.modules.update(saved)
