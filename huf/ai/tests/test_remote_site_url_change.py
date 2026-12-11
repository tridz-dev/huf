"""Changing a Remote Site's address retires what was classified against the old one (G4 must-fix 4)."""

from unittest.mock import MagicMock, patch

from huf.huf.doctype.remote_site import remote_site


def test_url_change_clears_tier_and_disables_servers():
	fake = MagicMock()
	fake.get_all.return_value = [
		MagicMock(**{"name": "C1"}),
	]
	fake._dict = lambda **kw: type("D", (), kw)()
	cred = fake.get_all.return_value[0]
	cred.name, cred.mcp_server = "C1", "S1"
	fake.db.exists.return_value = True
	fake.db.get_value.return_value = "S1"
	with patch.object(remote_site, "frappe", fake), patch("huf.ai.remote_site.binding.frappe", fake):
		remote_site.reset_credentials_for_site("Site A")
	calls = [c.args for c in fake.db.set_value.call_args_list]
	assert ("Remote Credential", "C1", {"tier": "", "escalation_capable": 0, "probed_at": None}) in calls
	assert ("MCP Server", "S1", "enabled", 0) in calls


def test_on_update_only_resets_when_url_changed():
	doc = remote_site.RemoteSite.__new__(remote_site.RemoteSite)
	doc.name = "Site A"
	for changed, expected in ((True, 1), (False, 0)):
		doc.is_new = lambda: False
		doc.has_value_changed = lambda f, c=changed: c and f == "site_url"
		with patch.object(remote_site, "reset_credentials_for_site") as reset:
			doc.on_update()
		assert reset.call_count == expected
