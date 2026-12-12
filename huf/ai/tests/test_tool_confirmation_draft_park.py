"""A draft test parks a call as a grant-carrying card only; a normal run stores a pending row (RFS-122)."""

import types
from unittest.mock import MagicMock, patch

from huf.ai import tool_confirmation as tc


class _Cache:
	def make_key(self, key, shared=False):
		return key

	def set(self, key, value, ex=None):
		pass


def _park(run_kind):
	inserted = []

	class Doc(types.SimpleNamespace):
		error = None
		reason = None

		def insert(self, **kw):
			inserted.append(self)
			self.name = "ATC-1"
			return self

		def get(self, key, default=None):
			return getattr(self, key, default)

	frappe = MagicMock()
	frappe.session.user = "u@x.com"
	frappe.db.get_value.return_value = run_kind
	frappe.get_doc.side_effect = lambda d: Doc(**d)
	with patch.object(tc, "frappe", frappe), patch.object(tc, "build_summary", return_value={}), patch(
		"huf.ai.tool_confirmation.flow_publish.bind_request", side_effect=lambda t, a: a
	), patch.object(tc, "_publish") as publish, patch.object(tc, "now_datetime"), patch.object(
		tc, "add_to_date", return_value=None
	), patch.object(tc, "iso_utc", return_value=None), patch(
		"huf.ai.draft_approvals._cache", return_value=_Cache()
	), patch("huf.ai.draft_approvals.frappe.session", types.SimpleNamespace(user="u@x.com")):
		card = tc.park("remote_site:create_document", {"doctype": "ToDo"}, "RUN-1", "C", "AG", "call_1")
	return card, inserted, publish


def test_draft_test_park_stores_no_row_but_carries_the_grant():
	card, inserted, publish = _park("draft_test")
	assert inserted == [] and not publish.called
	assert card["state"] == "pending" and card["grant_key"] and card["grant_nonce"] and card["id"].startswith("draft-")


def test_normal_run_still_stores_and_publishes_a_pending_row():
	card, inserted, publish = _park("agent")
	assert len(inserted) == 1 and publish.called and card["id"] == "ATC-1"
