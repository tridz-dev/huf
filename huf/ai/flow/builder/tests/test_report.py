"""Unit tests for the pure draft validation report assembler (T06-PR3). No site needed.

Run with: python -m unittest huf.ai.flow.builder.tests.test_report
"""

import unittest

from huf.ai.flow.builder import report


def _err(code="DANGLING_REFERENCE", node_id="n2", field="config.prompt", message="bad"):
	return report.item(node_id, field, code, message)


class TestFixFor(unittest.TestCase):
	def test_unreachable_removes_node(self):
		self.assertEqual(
			report.fix_for("UNREACHABLE_NODE", "n3", None),
			{"op": "remove_node", "node_id": "n3"},
		)

	def test_cycle_disconnects_from_node(self):
		self.assertEqual(report.fix_for("CYCLE", "n4", None), {"op": "disconnect", "from": "n4"})

	def test_config_field_is_cleared_with_null(self):
		fix = report.fix_for("AGENT_NOT_ACCESSIBLE", "n1", "config.agent")
		self.assertEqual(fix, {"op": "update_node_config", "node_id": "n1", "config": {"agent": None}})

	def test_nested_field_has_no_automatic_fix(self):
		self.assertIsNone(report.fix_for("DANGLING_REFERENCE", "n1", "config.a.b"))

	def test_no_node_no_fix(self):
		self.assertIsNone(report.fix_for("UNREACHABLE_NODE", None, None))

	def test_permission_gap_has_no_fix(self):
		self.assertIsNone(report.fix_for("PERMISSION_DENIED", "n1", "config.tool_id"))


class TestAssemble(unittest.TestCase):
	def test_empty_report_is_ok_in_both_modes(self):
		for mode in report.MODES:
			out = report.assemble(mode=mode)
			self.assertTrue(out["ok"], mode)
			self.assertEqual(
				set(out),
				{"ok", "mode", "errors", "issues", "warnings", "sensitive", "permission_gaps", "preflight", "suggested_fixes"},
			)

	def test_errors_block_in_both_modes(self):
		for mode in report.MODES:
			out = report.assemble(mode=mode, errors=[_err()])
			self.assertFalse(out["ok"], mode)
			self.assertEqual(out["errors"][0]["fix"]["op"], "update_node_config")

	def test_issue_blocks_in_publish_but_only_warns_in_draft(self):
		issue = [report.item("n5", "config.x", "BLANK", "Set x.")]
		publish = report.assemble(mode="publish", issues=issue)
		draft = report.assemble(mode="draft", issues=issue)
		self.assertFalse(publish["ok"])
		self.assertEqual(len(publish["issues"]), 1)
		self.assertTrue(draft["ok"])
		self.assertEqual(draft["issues"], [])
		self.assertEqual(len(draft["warnings"]), 1)

	def test_permission_gap_blocks_publish_only(self):
		gap = [report.item("n1", "config.tool_id", "PERMISSION_DENIED", "no access")]
		self.assertFalse(report.assemble(mode="publish", permission_gaps=gap)["ok"])
		draft = report.assemble(mode="draft", permission_gaps=gap)
		self.assertTrue(draft["ok"])
		self.assertEqual(draft["permission_gaps"], [])
		self.assertEqual(len(draft["warnings"]), 1)

	def test_error_preflight_blocks_publish_only(self):
		pre = [{"node_id": "n9", "code": "TEMPLATE_MISSING", "severity": "error"}]
		out = report.assemble(mode="publish", preflight=pre)
		self.assertFalse(out["ok"])
		self.assertEqual(out["preflight"][0]["message"], report.PREFLIGHT_MESSAGES["TEMPLATE_MISSING"])
		self.assertNotIn("severity", out["preflight"][0])
		self.assertTrue(report.assemble(mode="draft", preflight=pre)["ok"])

	def test_warning_preflight_never_blocks(self):
		pre = [{"node_id": "n9", "code": "TEMPLATE_UNCHECKED", "severity": "warning"}]
		self.assertTrue(report.assemble(mode="publish", preflight=pre)["ok"])

	def test_unknown_preflight_code_gets_generic_message(self):
		out = report.assemble(mode="draft", preflight=[{"node_id": "n1", "code": "SOMETHING_NEW"}])
		self.assertEqual(out["preflight"][0]["message"], report.GENERIC_PREFLIGHT_MESSAGE)

	def test_duplicates_collapse_by_node_field_code(self):
		out = report.assemble(mode="publish", errors=[_err(), _err(message="again")])
		self.assertEqual(len(out["errors"]), 1)

	def test_same_code_on_different_nodes_is_kept(self):
		out = report.assemble(mode="publish", errors=[_err(node_id="a"), _err(node_id="b")])
		self.assertEqual(len(out["errors"]), 2)

	def test_suggested_fixes_collect_every_fixable_item(self):
		out = report.assemble(
			mode="publish",
			errors=[report.item("n3", None, "UNREACHABLE_NODE", "unreachable")],
			permission_gaps=[report.item("n1", "config.tool_id", "PERMISSION_DENIED", "no")],
		)
		self.assertEqual(
			out["suggested_fixes"],
			[{"node_id": "n3", "code": "UNREACHABLE_NODE", "fix": {"op": "remove_node", "node_id": "n3"}}],
		)

	def test_sensitive_is_information_only(self):
		out = report.assemble(mode="publish", sensitive=[{"id": "n1", "label": "Web request"}])
		self.assertTrue(out["ok"])
		self.assertEqual(out["sensitive"], [{"id": "n1", "label": "Web request"}])

	def test_explicit_fix_is_kept(self):
		fix = {"op": "connect", "from": "a", "to": "b"}
		out = report.assemble(mode="publish", errors=[report.item("a", None, "X", "m", fix=fix)])
		self.assertEqual(out["errors"][0]["fix"], fix)

	def test_unknown_mode_is_rejected(self):
		with self.assertRaises(ValueError):
			report.assemble(mode="live")


class TestPermissionMessage(unittest.TestCase):
	def test_formats_values(self):
		msg = report.permission_message("PERMISSION_DENIED", ptype="read", doctype="Invoice")
		self.assertIn("read", msg)
		self.assertIn("Invoice", msg)

	def test_agent_copy_never_names_the_agent(self):
		self.assertNotIn("{", report.permission_message("AGENT_NOT_ACCESSIBLE"))

	def test_unknown_code_falls_back(self):
		self.assertTrue(report.permission_message("NOPE"))


if __name__ == "__main__":
	unittest.main()
