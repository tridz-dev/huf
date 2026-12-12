"""N-2: the approval card is published only after the pending row is committed. Mocked; no DB."""

import types
from unittest.mock import MagicMock, patch

from huf.ai import tool_confirmation as tc
from huf.ai.tool_confirmation import followup as fu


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
	assert order == ["commit", ("publish", False)]  # emitted directly: nothing commits in between


def _decided(**over):
	return types.SimpleNamespace(
		name="ATC-1", tool="remote_site:create_document", conversation="CONV-1", agent="AG",
		agent_run="RUN-1", tool_call_id="call_1", reason=None, summary='{"action": "Create Customer"}', **over,
	)


def _followup(state, result=None):
	rows = []
	frappe = MagicMock()
	frappe.get_doc.side_effect = lambda r: rows.append(r) or MagicMock()
	with patch.object(fu, "frappe", frappe), patch.object(fu, "_next_index", return_value=3):
		tc._append_followup(_decided(), state, result)
	return rows


def test_followup_adds_a_visible_assistant_message_for_each_outcome():
	for state, word in (("executed", "done"), ("denied", "denied"), ("failed", "failed")):
		rows = _followup(state, {"error": "boom"})
		visible = rows[-1]
		assert len(rows) == 2 and visible["role"] == "agent" and visible["kind"] == "Message"
		assert visible["agent_run"] == "RUN-1" and word in visible["content"]


def test_no_visible_message_when_the_row_expires():
	assert len(_followup("expired", {})) == 1


def test_denied_marks_a_successful_run_not_executed():
	frappe = MagicMock()
	frappe.db.get_value.return_value = "Success"
	with patch.object(fu, "frappe", frappe):
		tc._mark_run_denied(_decided())
	values = frappe.db.set_value.call_args.args[2]
	assert values["status"] == "Failed" and values["error_code"] == "approval_denied"


def test_denied_leaves_a_run_that_is_not_success_alone():
	frappe = MagicMock()
	frappe.db.get_value.return_value = "Failed"
	with patch.object(fu, "frappe", frappe):
		tc._mark_run_denied(_decided())
	frappe.db.set_value.assert_not_called()


def test_visible_text_caps_and_cleans_the_action_and_error():
	doc = _decided()
	doc.summary = '{"action": "' + "x" * 500 + '\\u0007\\nbell"}'
	text = tc._visible_text(doc, "failed", {"result": {"error": "e\x00" * 400}})
	assert "x" * 201 not in text and "\x07" not in text and "\x00" not in text and "\n" not in text
	assert len(text) < 200 + 300 + 100


def test_grant_is_issued_only_for_draft_rows():
	real = types.SimpleNamespace(name="ATC-9", state="pending", tool="t", raw_args="{}", agent="AG")
	assert tc._grant_field(real) == {}
	draft = types.SimpleNamespace(name="draft-abc", state="pending", tool="t", raw_args="{}", agent="AG")
	with patch("huf.ai.draft_approvals.issue_nonce", return_value="n") as nonce, patch(
		"huf.ai.draft_approvals.grant_key", return_value="k"
	):
		assert tc._grant_field(real) == {}
		assert tc._grant_field(draft)["grant_nonce"] == "n"
		nonce.assert_called_once()


def test_run_with_a_denied_call_does_not_finish_as_success():
	from huf.ai.agent import integration
	from huf.ai.tool_confirmation import followup

	frappe = MagicMock()
	frappe.db._cursor.rowcount = 1
	with patch.object(integration, "frappe", frappe), patch.object(
		followup, "denied_tool_for_run", return_value="remote_site:create_document"
	), patch.object(integration, "now_datetime", return_value="t"), patch("huf.ai.run_control.settle_parked_tool_calls"), patch(
		"huf.ai.run_control.mark_cancelled_tool_calls"
	):
		integration._guarded_finish_started_run("RUN-1", "Success", response="ok")
	args = frappe.db.sql.call_args[0]
	assert args[1][0] == "Failed" and "approval_denied" in args[1]


def test_denied_tool_ignores_a_non_string_lookup_result():
	with patch.object(fu, "frappe", MagicMock()):
		assert fu.denied_tool_for_run("RUN-1") is None
	frappe = MagicMock()
	frappe.db.get_value.return_value = "remote_site:create_document"
	with patch.object(fu, "frappe", frappe):
		assert fu.denied_tool_for_run("RUN-1") == "remote_site:create_document"
