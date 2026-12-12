"""Patch that sets the SSH network opt-out on sites that already use SSH Connections."""

import types

import pytest

from huf.patches.v1 import allow_unrestricted_ssh_network_for_existing as patch


class _DB:
	def __init__(self, has_doctype=True, count=0):
		self.has_doctype, self._count = has_doctype, count

	def exists(self, doctype, name=None):
		return self.has_doctype

	def count(self, doctype):
		return self._count


@pytest.fixture
def site(monkeypatch):
	state = types.SimpleNamespace(conf={}, written=[], db=_DB())
	fake = types.SimpleNamespace(conf=state.conf, db=state.db)
	monkeypatch.setattr(patch, "frappe", fake)
	import frappe.installer as installer

	def update(key, value, *a, **k):
		state.written.append((key, value))
		state.conf[key] = value

	monkeypatch.setattr(installer, "update_site_config", update)

	def use(**kw):
		fake.db = _DB(**kw)

	state.use = use
	return state


def test_sets_opt_out_when_connections_exist(site):
	site.use(count=2)
	patch.execute()
	assert site.written == [("huf_ssh_allow_unrestricted_network", 1)]


def test_idempotent(site):
	site.use(count=2)
	patch.execute()
	patch.execute()
	assert len(site.written) == 1


def test_no_connections_stays_closed(site):
	site.use(count=0)
	patch.execute()
	assert site.written == []


def test_missing_doctype_is_a_noop(site):
	site.use(has_doctype=False, count=3)
	patch.execute()
	assert site.written == []


def test_operator_value_is_never_overwritten(site):
	site.use(count=3)
	site.conf["huf_ssh_allow_unrestricted_network"] = 0
	patch.execute()
	assert site.written == []
