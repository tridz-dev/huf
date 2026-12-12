"""Disabling a Remote Site stops live calls on its derived servers."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from huf.ai.remote_site import binding
from huf.huf.doctype.remote_site import remote_site


def _site(changed):
	doc = remote_site.RemoteSite.__new__(remote_site.RemoteSite)
	doc.name = "Site A"
	doc.is_new = lambda: False
	doc.has_value_changed = lambda f: f in changed
	return doc


def test_enabled_change_refreshes_derived_servers():
	doc = _site({"enabled"})
	with patch.object(remote_site, "refresh_servers_for_site") as refresh, patch.object(
		remote_site, "reset_credentials_for_site"
	) as reset:
		doc.on_update()
	refresh.assert_called_once_with("Site A")
	reset.assert_not_called()


def test_other_change_does_not_refresh():
	doc = _site({"description"})
	with patch.object(remote_site, "refresh_servers_for_site") as refresh:
		doc.on_update()
	refresh.assert_not_called()


def test_refresh_syncs_each_credential_with_a_server():
	fake = MagicMock()
	fake.get_all.return_value = [SimpleNamespace(name="C1", mcp_server="S1"), SimpleNamespace(name="C2", mcp_server=None)]
	with patch.object(remote_site, "frappe", fake), patch.object(binding, "sync_derived_server_state") as sync:
		remote_site.refresh_servers_for_site("Site A")
	assert sync.call_count == 1


def test_server_refused_at_run_time_when_site_disabled():
	fake = MagicMock()
	fake.db.get_value.side_effect = lambda dt, name, field=None, **kw: {
		("MCP Server", "S1"): "C1", ("Remote Credential", "C1"): "Site A", ("Remote Site", "Site A"): 0,
	}[(dt, name)]
	with patch.object(binding, "frappe", fake):
		assert binding.server_allowed_for_agent(MagicMock(), "S1") is False
