"""Keep `frappe.utils.now_datetime()` self-contained for mocked unit tests.

On a live bench `now_datetime()` resolves the site timezone through
`frappe.get_system_settings("time_zone")`, which loads the System Settings doc
via `frappe.client_cache.get_doc` -> `frappe.get_doc` and pickles the result.
Tests that replace `frappe.get_doc` / `frappe.get_all` with strict fakes then
break inside Frappe's own cache (unexpected doctype, unpicklable fakes). The
product code is right to call `now_datetime()`; the tests only need the
timezone lookup pinned. Use from a test module as:

	from huf.ai.tests.subscription._tz_isolation import setUpModule, tearDownModule  # noqa: F401
"""

from unittest import mock

import frappe

_patcher = None


def setUpModule():
	global _patcher
	_patcher = mock.patch.object(frappe, "get_system_settings", return_value="UTC")
	_patcher.start()


def tearDownModule():
	global _patcher
	if _patcher is not None:
		_patcher.stop()
		_patcher = None
