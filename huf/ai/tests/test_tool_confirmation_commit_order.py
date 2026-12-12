"""N-2: the approval card is published only after the pending row is committed. Mocked; no DB."""

import types
from unittest.mock import MagicMock, patch

from huf.ai import tool_confirmation as tc


class _Doc(types.SimpleNamespace):
	error = None
	reason = None

	def insert(self, **kw):
		self.name = "ATC-1"
		return self

	def get(self, key, default=None):
		return getattr(self, key, default)


def test_publish_happens_after_the_row_is_committed():
	order = []
	frappe = MagicMock()
	frappe.session.user = "u@x.com"
	frappe.db.get_value.return_value = "agent"
	frappe.db.commit.side_effect = lambda: order.append("commit")
	frappe.get_doc.side_effect = lambda d: _Doc(**d)
	frappe.publish_realtime.side_effect = lambda **kw: order.append(("publish", kw["after_commit"]))
	with patch.object(tc, "frappe", frappe), patch.object(tc, "build_summary", return_value={}), patch(
		"huf.ai.tool_confirmation.flow_publish.bind_request", side_effect=lambda t, a: a
	), patch.object(tc, "now_datetime"), patch.object(tc, "add_to_date", return_value=None), patch.object(
		tc, "iso_utc", return_value=None
	), patch.object(tc, "_grant_field", return_value={}):
		tc.park("remote_site:create_document", {"doctype": "ToDo"}, "RUN-1", "CONV-1", "AG", "call_1")
	assert order == ["commit", ("publish", True)]
