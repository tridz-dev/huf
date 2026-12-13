"""The approval card must really be emitted when ``_realtime_log`` was pre-seeded as safe_commit used to leave it."""

import types
from unittest.mock import MagicMock, patch

import frappe

from huf.ai import tool_confirmation as tc
from huf.ai import transaction


def _doc():
	return types.SimpleNamespace(
		name="ATC-1", tool="t", conversation="CONV-1", agent="AG", agent_run="RUN-1", user="u@x.com",
		state="pending", raw_args=None, get=lambda k, d=None: d,
	)


def test_publish_after_commit_false_emits_with_a_seeded_log():
	frappe.local._realtime_log = []  # what the old safe_commit left behind: no flush callback
	emitted = []
	with patch("frappe.realtime.emit_via_redis", side_effect=lambda *a, **k: emitted.append(a)), patch.object(
		tc, "_serialize", return_value={"id": "ATC-1"}
	):
		tc._publish("approval-requested", _doc(), "RUN-1", after_commit=False)
	assert emitted
	del frappe.local._realtime_log


def test_safe_commit_no_longer_seeds_the_log():
	frappe.local.pop("_realtime_log", None) if hasattr(frappe.local, "pop") else None
	if hasattr(frappe.local, "_realtime_log"):
		del frappe.local._realtime_log
	with patch.object(transaction.frappe.db, "commit"):
		transaction.safe_commit()
	assert not hasattr(frappe.local, "_realtime_log")
