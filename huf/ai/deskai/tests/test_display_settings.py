"""display_settings endpoints: logged-in users only."""

# ruff: noqa: S101

from types import SimpleNamespace

import frappe
import pytest

from huf.ai.deskai.studio_authoring import generic_actions, lending


@pytest.mark.parametrize("module", [generic_actions, lending])
def test_display_settings_requires_login(monkeypatch, module):
	fake = SimpleNamespace(
		session=SimpleNamespace(user="Guest"),
		db=SimpleNamespace(get_single_value=lambda *a: "dd-mm-yyyy"),
	)
	monkeypatch.setattr(module, "frappe", fake)
	with pytest.raises(frappe.PermissionError):
		module.display_settings()
	fake.session.user = "librarian@example.com"
	assert module.display_settings() == {"date_format": "dd-mm-yyyy"}
