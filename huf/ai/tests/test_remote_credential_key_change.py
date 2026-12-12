"""A direct desk/REST save that changes the key leaves the tier empty and the derived server off (RFS-095)."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from huf.huf.doctype.remote_credential import remote_credential as rc


class _Flags:
	def __getattr__(self, name):
		return None


def _cred(changed, tier="read-only", server="S1"):
	doc = rc.RemoteCredential.__new__(rc.RemoteCredential)
	doc.flags = _Flags()
	doc.is_new = lambda: False
	doc.has_value_changed = lambda f: f in changed
	doc.get_doc_before_save = lambda: SimpleNamespace(get=lambda f: {"tier": tier, "escalation_capable": 0}.get(f))
	doc.tier, doc.escalation_capable, doc.revoked = tier, 0, 0
	doc.name, doc.mcp_server = "C1", server
	doc.get = lambda f, d=None: getattr(doc, f, d)
	return doc


@pytest.mark.parametrize("field", ["api_key", "api_secret", "site"])
def test_direct_key_change_clears_tier_and_flags_retire(field):
	doc = _cred({field})
	doc.validate()
	assert doc.tier == "" and doc.escalation_capable == 0
	assert doc.flags.retire_server is True


def test_unrelated_change_keeps_tier():
	doc = _cred({"label"})
	doc.validate()
	assert doc.tier == "read-only" and not doc.flags.retire_server


def test_on_update_disables_derived_server_after_key_change():
	doc = _cred({"api_key"})
	doc.validate()
	fake = MagicMock()
	fake.db.exists.return_value = True
	with patch("huf.ai.remote_site.binding.frappe", fake):
		doc.on_update()
	fake.db.set_value.assert_called_with("MCP Server", "S1", "enabled", 0, update_modified=False)


def test_empty_tier_is_not_bindable_until_reprobed():
	from huf.ai.remote_site import policy

	assert "not been tested" in policy.check_bindable("", 0, 0)


def test_unrevoking_clears_tier_until_reprobed():
	doc = _cred({"revoked"})
	doc.revoked = 0
	doc.validate()
	assert doc.tier == "" and doc.escalation_capable == 0 and doc.flags.retire_server is True


def test_revoking_does_not_wipe_tier_here():
	doc = _cred({"revoked"})
	doc.revoked = 1
	doc.validate()
	assert doc.tier == "read-only"
