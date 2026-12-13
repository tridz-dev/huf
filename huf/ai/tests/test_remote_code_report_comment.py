"""Code-report flag changes are logged as an Info comment on the Agent, not via doctype track_changes (RFS-099)."""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

from huf.huf.doctype.agent_remote_binding import agent_remote_binding as arb


class _Row(dict):
	__getattr__ = dict.get

	def get(self, k, d=None):
		return super().get(k, d)

	def is_new(self):
		return self.get("new", False)


def _agent(row):
	agent = MagicMock()
	agent.doctype, agent.name = "Agent", "A1"
	agent.get = lambda f, d=None: {"remote_bindings": [row], "name": "A1"}.get(f, d)
	return agent


def _run(row, stored):
	fake = MagicMock()
	fake.db.get_value.return_value = stored
	fake.session.user = "admin@example.com"
	fake.throw.side_effect = RuntimeError("blocked")
	with patch.object(arb, "frappe", fake), patch.object(arb, "_", lambda t: t):
		arb.validate_rows(_agent(row), roles=["System Manager"])
	return fake


def test_change_is_logged_with_old_new_and_user():
	row = _Row(name="R1", credential="C1", allow_code_reports=1, code_reports_ack=1)
	fake = _run(row, {"allow_code_reports": 0, "code_reports_ack": 0})
	doc = fake.get_doc.call_args.args[0]
	assert doc["comment_type"] == "Info" and doc["reference_doctype"] == "Agent" and doc["reference_name"] == "A1"
	for expected in ("allow_code_reports: 0 -> 1", "code_reports_ack: 0 -> 1", "admin@example.com", "C1"):
		assert expected in doc["content"]


def test_unchanged_flags_log_nothing():
	row = _Row(name="R1", credential="C1", allow_code_reports=1, code_reports_ack=1)
	fake = _run(row, {"allow_code_reports": 1, "code_reports_ack": 1})
	fake.get_doc.assert_not_called()


def test_agent_doctype_no_longer_tracks_changes():
	path = Path(arb.__file__).parents[1] / "agent" / "agent.json"
	assert not json.loads(path.read_text()).get("track_changes")
