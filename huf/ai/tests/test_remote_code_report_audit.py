"""Code-report flag rules and audit line. No network, no DB."""

from huf.ai.remote_site import policy
from huf.huf.doctype.agent_remote_binding import agent_remote_binding as arb


def test_flag_rules(monkeypatch):
	monkeypatch.setattr(arb, "_", lambda s: s)
	assert arb.check_code_report_flags(0, 0) is None
	assert arb.check_code_report_flags(1, 0, 0, ["System Manager"])  # no ack
	assert arb.check_code_report_flags(1, 1, 0, ["Sales User"])  # not admin
	assert arb.check_code_report_flags(1, 1, 0, ["Huf Manager"]) is None
	assert arb.check_code_report_flags(1, 1, 1, ["Sales User"]) is None  # unchanged, already on


def test_ack_text_exposed():
	assert "ignore User Permissions" in arb.CODE_REPORTS_ACK_TEXT


def test_run_report_description_not_read_only():
	text = policy.run_report_tool_def()["description"]
	assert "Read only" not in text and "raw SQL" in text


def test_audit_logs_counts_not_data(monkeypatch):
	import types

	from huf.ai import mcp_client

	lines = []
	logger = types.SimpleNamespace(info=lambda fmt, *a: lines.append(fmt % a))
	monkeypatch.setattr(mcp_client.frappe, "logger", lambda name: logger)
	monkeypatch.setattr(mcp_client.frappe, "session", types.SimpleNamespace(user="u@x.com"), raising=False)
	server = types.SimpleNamespace(name="srv", managed_by_credential="cred")
	mcp_client._audit_code_report(server, "agent1", "Sales", "Script Report", {"total_rows": 3, "rows": [["SECRETROW"]]})
	assert "rows=3" in lines[0] and "SECRETROW" not in lines[0]


def test_audit_line_emitted_when_logger_defaults_to_error(monkeypatch):
	"""RFS-097: frappe loggers default to ERROR/WARNING, so the INFO audit line must raise the level itself."""
	import logging

	from huf.ai import mcp_client

	records = []

	class _Capture(logging.Handler):
		def emit(self, record):
			records.append(record.getMessage())

	logger = logging.getLogger("huf.remote_site.audit.test")
	logger.handlers = [_Capture()]
	logger.setLevel(logging.ERROR)
	monkeypatch.setattr(mcp_client.frappe, "logger", lambda name: logger)
	monkeypatch.setattr(mcp_client.frappe, "session", __import__("types").SimpleNamespace(user="u@x.com"), raising=False)
	server = __import__("types").SimpleNamespace(name="srv", managed_by_credential="cred")
	mcp_client._audit_code_report(server, "agent1", "Sales", "Query Report", {"total_rows": 2, "rows": [["SECRETROW"]]})
	assert len(records) == 1 and "rows=2" in records[0] and "SECRETROW" not in records[0]
