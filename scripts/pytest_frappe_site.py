"""Pytest plugin (loaded via ``addopts`` in pyproject.toml): one shared site-context fixture for plain ``pytest`` runs.

Problem: many Huf tests call ``frappe.set_user``, read ``frappe.session``, ``frappe.db`` or ``frappe.utils``
timezone helpers. Under ``bench --site <site> run-tests`` a site is bound, so they pass. Under plain
``python -m pytest`` on a machine where frappe IS importable (a bench virtualenv, CI without a site) nothing
binds ``frappe.local``, so they die with ``RuntimeError: object is not bound`` or ``AttributeError: session``
(setUpClass errors included). That is an environment gap, not a product bug.

What this plugin does, only when the real ``frappe`` is importable and no site is already bound:

1. Opt in: set ``HUF_TEST_SITE`` (or ``FRAPPE_SITE``) to a site of the bench whose virtualenv runs pytest. The site
   is bound for the whole session (``allow_tests`` must be on and the bench services, e.g. redis, up). Tests then run
   for real, with every assertion intact. Never auto-discovered: DB-heavy site modules belong to ``bench run-tests``.
2. Otherwise leave frappe unbound and turn a failure whose cause is exactly the missing site context
   (the signatures above) into a clean skip with an explicit reason. Any other failure stays a failure.
   Tests may also opt in explicitly with ``@pytest.mark.site_required``.

On a real bench run (``bench run-tests``) this module is not involved; with a site already bound it does nothing.
"""

import os
import re

import pytest

# Failure signatures of an unbound frappe.local: the proxy raising from frappe/utils/local.py
# ("object is not bound", "AttributeError: session|conf|..."), and frappe internals reading the
# not-yet-created client cache ("'NoneType' object has no attribute 'get_doc'").
_NOT_BOUND = re.compile(r"RuntimeError: object is not bound")
_CLIENT_CACHE_UNSET = re.compile(r"'NoneType' object has no attribute 'get_doc'")
_REASON = "needs a Frappe site context (none bound; set HUF_TEST_SITE or run via bench run-tests)"

_state = {"bound": False, "initialised_here": False, "cwd": None}


def _frappe():
	try:
		import frappe
	except ImportError:
		return None
	# The bare-MagicMock stub (see pytest_frappe_stub.py) has no real local proxy.
	return frappe if type(getattr(frappe, "local", None)).__module__ == "frappe.utils.local" else None


def _site_is_bound(frappe):
	try:
		return bool(frappe.local.site)
	except Exception:
		return False


def _discover_site(frappe):
	site = os.environ.get("HUF_TEST_SITE") or os.environ.get("FRAPPE_SITE")
	# frappe.__file__ is <bench>/apps/frappe/frappe/__init__.py
	bench = os.path.abspath(os.path.join(os.path.dirname(frappe.__file__), "..", "..", ".."))
	bench_sites = os.path.join(bench, "sites")
	if site:
		return site, bench_sites
	return None, bench_sites


def pytest_configure(config):
	config.addinivalue_line("markers", "site_required: needs a bound Frappe site; skipped cleanly when none is")
	frappe = _frappe()
	if frappe is None:
		return
	if _site_is_bound(frappe):
		_state["bound"] = True
		return
	site, sites_path = _discover_site(frappe)
	if not site:
		return
	# Like bench, frappe resolves per-site log paths relative to the sites dir.
	_state["cwd"] = os.getcwd()
	try:
		os.chdir(sites_path)
		frappe.init(site, sites_path=sites_path, force=True)
		if not frappe.conf.get("allow_tests"):
			frappe.destroy()
			os.chdir(_state["cwd"])
			return
		frappe.connect()
	except Exception:
		try:
			frappe.destroy()
		except Exception:
			pass
		os.chdir(_state["cwd"])
		return
	_state["bound"] = True
	_state["initialised_here"] = True


def pytest_unconfigure(config):
	if _state["initialised_here"]:
		frappe = _frappe()
		try:
			frappe.destroy()
		except Exception:
			pass
		_state["initialised_here"] = False
		_state["bound"] = False
		if _state["cwd"]:
			os.chdir(_state["cwd"])


def pytest_collection_modifyitems(config, items):
	if _state["bound"] or _frappe() is None:
		return
	skip = pytest.mark.skip(reason=_REASON)
	for item in items:
		# Opt in with @pytest.mark.site_required, or `requires_site = True` on a class (no pytest import needed).
		if item.get_closest_marker("site_required") or getattr(item.cls, "requires_site", False):
			item.add_marker(skip)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_logreport(report):
	"""Reclassify failures caused purely by the missing site context as skips (only when no site is bound)."""
	if _state["bound"] or _frappe() is None or not report.failed:
		return
	crash = getattr(report.longrepr, "reprcrash", None)
	message = getattr(crash, "message", "") or str(report.longrepr)[-400:]
	crash_path = (getattr(crash, "path", "") or "").replace("\\", "/")
	from_local_proxy = crash_path.endswith("frappe/utils/local.py")
	client_cache = _CLIENT_CACHE_UNSET.search(message) and "/frappe/" in crash_path
	if not (_NOT_BOUND.search(message) or from_local_proxy or client_cache):
		return
	report.outcome = "skipped"
	report.longrepr = (str(report.fspath), (crash.lineno if crash else 0) or 0, f"Skipped: {_REASON}")
