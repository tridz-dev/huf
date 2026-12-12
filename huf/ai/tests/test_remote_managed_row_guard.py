"""A managed MCP Server row cannot be hand-edited to point its stored key elsewhere."""

from unittest.mock import MagicMock, patch

import pytest

from huf.ai.remote_site import binding, binding_guards


class _Err(Exception):
	pass


class _Flags:
	from_binding = None


class _Server(dict):
	def __init__(self, changed=(), new=False, **kw):
		super().__init__(managed_by_credential="C1", server_url="https://a.example.com/api/method/frappe_mcp", **kw)
		self.flags, self._changed, self._new = _Flags(), set(changed), new

	def get(self, k, d=None):
		return super().get(k, d)

	def __getattr__(self, k):
		return self.get(k)

	def is_new(self):
		return self._new

	def has_value_changed(self, f):
		return f in self._changed

	def get_doc_before_save(self):
		return {}


def _fake(site_url="https://a.example.com"):
	fake = MagicMock()
	fake.throw.side_effect = _Err("refused")
	fake.db.get_value.side_effect = lambda dt, name, field=None, **kw: {
		"Remote Credential": "Site A", "Remote Site": site_url
	}[dt]
	return fake


def _check(server, fake):
	with patch.object(binding, "frappe", fake), patch.object(binding_guards, "frappe", fake), patch.object(binding, "_", lambda t: t), patch.object(binding_guards, "_", lambda t: t), patch.object(
		binding.policy, "normalise_site_url", lambda u: (u, None)
	):
		binding.assert_managed_row_untouched(server)


@pytest.mark.parametrize("field", ["server_url", "auth_header_value", "auth_header_name", "managed_by_credential"])
def test_hand_edit_refused(field):
	with pytest.raises(_Err):
		_check(_Server(changed={field}), _fake())


def test_binding_code_may_write():
	server = _Server(changed={"server_url"})
	server.flags.from_binding = True
	_check(server, _fake())


def test_untouched_row_with_matching_url_passes():
	_check(_Server(), _fake())


def test_url_pointing_at_another_host_refused():
	with pytest.raises(_Err):
		_check(_Server(), _fake(site_url="https://other.example.com"))


def test_unmanaged_row_ignored():
	server = _Server(changed={"server_url"})
	server["managed_by_credential"] = None
	_check(server, _fake())
