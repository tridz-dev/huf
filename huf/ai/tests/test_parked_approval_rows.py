"""Awaiting Approval tool calls survive run end and only fail on cancel/deny/expiry (in-memory fake DB; no bench)."""

import json
import unittest
from unittest.mock import patch

from huf.ai import run_control as rc

PENDING = json.dumps({"type": "confirmation_request", "id": "ATC-1", "state": "pending"})
FINISH_MSG = "Run finished before the tool completed"


class FakeDB:
	"""Just enough of frappe.get_all / frappe.db for run_control's tool-call code."""

	def __init__(self, rows):
		self.rows = {r["name"]: dict(r) for r in rows}
		self.runs = {}

	def _match(self, row, filters):
		for k, v in filters.items():
			if isinstance(v, list) and v and v[0] == "in":
				if row.get(k) not in v[1]:
					return False
			elif isinstance(v, list) and v and v[0] == "<":
				continue
			elif row.get(k) != v:
				return False
		return True

	def get_all(self, doctype, filters=None, fields=None, **kw):
		from types import SimpleNamespace

		out = []
		for r in self.rows.values():
			if self._match(r, filters or {}):
				out.append(SimpleNamespace(**r, get=lambda k, d=None, _r=r: _r.get(k, d)))
		return out

	def set_value(self, doctype, name, a, b=None, **kw):
		self.rows[name].update(a if isinstance(a, dict) else {a: b})

	def get_value(self, doctype, name, field=None, *a, **kw):
		return self.runs.get(name)


def _row(name, status, result=None):
	return {"name": name, "agent_run": "R1", "tool": "t", "call_id": "c-" + name, "status": status, "tool_result": result}


class TestParkedRows(unittest.TestCase):
	def _env(self, rows):
		db = FakeDB(rows)
		self.db = db
		self.stack = [
			patch.object(rc.frappe, "get_all", db.get_all),
			patch.object(rc.frappe, "db", db, create=True),
			patch("huf.ai.providers.litellm._publish_stream_tool_outcome"),
		]
		for p in self.stack:
			p.start()
			self.addCleanup(p.stop)

	def status(self, name):
		return self.db.rows[name]["status"]

	def _finish(self):
		rc.settle_parked_tool_calls("R1")
		rc.mark_cancelled_tool_calls("R1", message=FINISH_MSG)

	def test_awaiting_row_stays_pending_when_run_finishes(self):
		self._env([_row("A", "Awaiting Approval", PENDING), _row("B", "Started")])
		self._finish()
		self.assertEqual(self.status("A"), "Awaiting Approval")
		self.assertEqual(self.status("B"), "Failed")

	def test_legacy_started_parked_row_becomes_awaiting_not_failed(self):
		self._env([_row("A", "Started", PENDING)])
		self._finish()
		self.assertEqual(self.status("A"), "Awaiting Approval")

	def test_stale_sweep_message_keeps_parked_row(self):
		self._env([_row("A", "Awaiting Approval", PENDING)])
		rc.mark_cancelled_tool_calls("R1", message=rc.STALE_RUN, checkpoint=False)
		self.assertEqual(self.status("A"), "Awaiting Approval")

	def test_explicit_user_cancel_fails_parked_row(self):
		self._env([_row("A", "Awaiting Approval", PENDING)])
		rc.mark_cancelled_tool_calls("R1", message=rc.CANCELLED_BY_USER)
		self.assertEqual(self.status("A"), "Failed")

	def test_tool_call_sweep_leaves_awaiting_rows(self):
		self._env([_row("A", "Awaiting Approval", PENDING)])
		self.db.runs["R1"] = "Success"
		self.assertEqual(rc.sweep_stale_tool_calls(), 0)
		self.assertEqual(self.status("A"), "Awaiting Approval")

	def test_tool_call_sweep_leaves_legacy_started_parked_row(self):
		self._env([_row("A", "Started", PENDING)])
		self.db.runs["R1"] = "Success"
		self.assertEqual(rc.sweep_stale_tool_calls(), 0)
		self.assertEqual(self.status("A"), "Started")

	def test_decision_resolves_the_row(self):
		from types import SimpleNamespace

		for state, want in (("executed", "Completed"), ("denied", "Failed"), ("expired", "Failed"), ("failed", "Failed")):
			with self.subTest(state):
				db = FakeDB([_row("A", "Awaiting Approval", PENDING)])
				with patch.object(rc.frappe, "get_all", db.get_all), patch.object(rc.frappe, "db", db, create=True):
					rc.resolve_parked_tool_call(SimpleNamespace(agent_run="R1", tool_call_id="c-A"), state)
				self.assertEqual(db.rows["A"]["status"], want)

	def test_decision_does_not_touch_other_statuses(self):
		from types import SimpleNamespace

		self._env([_row("A", "Completed")])
		rc.resolve_parked_tool_call(SimpleNamespace(agent_run="R1", tool_call_id="c-A"), "denied")
		self.assertEqual(self.status("A"), "Completed")


if __name__ == "__main__":
	unittest.main()
