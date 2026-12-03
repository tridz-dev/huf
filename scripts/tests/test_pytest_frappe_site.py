"""Tests for scripts/pytest_frappe_site.py: only site-context failures become skips; real failures stay failures."""

from types import SimpleNamespace

import pytest

from scripts import pytest_frappe_site as plugin


def _report(message, path="/bench/apps/frappe/frappe/utils/local.py", failed=True):
	crash = SimpleNamespace(message=message, path=path, lineno=55)
	return SimpleNamespace(
		failed=failed, outcome="failed" if failed else "passed", longrepr=SimpleNamespace(reprcrash=crash), fspath="t.py"
	)


@pytest.fixture
def unbound(monkeypatch):
	monkeypatch.setattr(plugin, "_frappe", lambda: object())
	monkeypatch.setitem(plugin._state, "bound", False)


@pytest.mark.parametrize(
	"message,path",
	[
		("RuntimeError: object is not bound", "/b/apps/frappe/frappe/utils/local.py"),
		("AttributeError: session", "/b/apps/frappe/frappe/utils/local.py"),
		("AttributeError: conf", "/b/apps/frappe/frappe/utils/local.py"),
		("AttributeError: 'NoneType' object has no attribute 'get_doc'", "/b/apps/frappe/frappe/core/x.py"),
	],
)
def test_site_context_failures_become_skips(unbound, message, path):
	report = _report(message, path)
	plugin.pytest_runtest_logreport(report)
	assert report.outcome == "skipped"
	assert "site context" in report.longrepr[2]


@pytest.mark.parametrize(
	"message,path",
	[
		("AssertionError: 1 != 2", "/repo/huf/ai/tests/test_x.py"),
		("AttributeError: 'Foo' object has no attribute 'bar'", "/repo/huf/ai/x.py"),
		("AttributeError: 'NoneType' object has no attribute 'get_doc'", "/repo/huf/ai/x.py"),
	],
)
def test_real_failures_stay_failures(unbound, message, path):
	report = _report(message, path)
	plugin.pytest_runtest_logreport(report)
	assert report.outcome == "failed"


def test_nothing_changes_when_a_site_is_bound(monkeypatch):
	monkeypatch.setattr(plugin, "_frappe", lambda: object())
	monkeypatch.setitem(plugin._state, "bound", True)
	report = _report("RuntimeError: object is not bound")
	plugin.pytest_runtest_logreport(report)
	assert report.outcome == "failed"
