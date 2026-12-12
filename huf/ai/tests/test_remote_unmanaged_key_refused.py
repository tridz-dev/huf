"""An unmanaged MCP Server may not carry the key of a non-bindable Remote Credential (RFS-094)."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from huf.ai.remote_site import binding, binding_guards


class _Doc(dict):
	def get(self, k, d=None):
		return super().get(k, d)


class _Frappe:
	class ValidationError(Exception):
		pass


def _server(value, managed=None, rows=()):
	return _Doc(managed_by_credential=managed, auth_header_value=value, custom_headers=list(rows))


def _run(server, creds):
	fake = MagicMock()
	fake.get_all.return_value = [SimpleNamespace(name=n, **c) for n, c in creds.items()]
	fake.throw.side_effect = _Frappe.ValidationError("refused")

	def get_doc(_dt, name):
		doc = MagicMock()
		doc.get_password.side_effect = lambda f, raise_exception=True: {"api_key": "K" + name, "api_secret": "S" + name}[f]
		return doc

	fake.get_doc.side_effect = get_doc
	with patch.object(binding, "frappe", fake), patch.object(binding_guards, "frappe", fake):
		binding.assert_no_non_bindable_key(server)
	return fake


BUILDER = {"tier": "builder", "escalation_capable": 0, "revoked": 0}
UNPROBED = {"tier": "", "escalation_capable": 0, "revoked": 0}
OK = {"tier": "read-only", "escalation_capable": 0, "revoked": 0}
REVOKED = {"tier": "read-only", "escalation_capable": 0, "revoked": 1}


@pytest.mark.parametrize("cred", [BUILDER, UNPROBED, REVOKED, {**OK, "escalation_capable": 1}])
@pytest.mark.parametrize("fmt", ["token KC1:SC1", "KC1:SC1", "Bearer KC1:SC1"])
def test_matching_key_refused(cred, fmt):
	with pytest.raises(_Frappe.ValidationError):
		_run(_server(fmt), {"C1": cred})


def test_custom_header_row_refused():
	row = _Doc(header_value="token KC1:SC1")
	with pytest.raises(_Frappe.ValidationError):
		_run(_server(None, rows=[row]), {"C1": BUILDER})


def test_bindable_credential_key_is_allowed():
	_run(_server("token KC1:SC1"), {"C1": OK})


def test_unrelated_header_allowed():
	_run(_server("token other:thing"), {"C1": BUILDER})


def test_managed_server_skipped():
	fake = _run(_server("token KC1:SC1", managed="C1"), {"C1": BUILDER})
	fake.get_all.assert_not_called()
