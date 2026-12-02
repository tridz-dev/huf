import types
from unittest import TestCase
from unittest.mock import MagicMock, patch

from huf.ai.knowledge import scope
from huf.ai.knowledge.scope import apply_scope, parse_mentions


class TestScope(TestCase):
	def test_parses_mentions_in_order_without_duplicates(self):
		text = "What is the refund window? #[Refund Policy] and #[Help Center] #[Refund Policy]"
		self.assertEqual(parse_mentions(text), ["Refund Policy", "Help Center"])

	def test_ignores_plain_hashes_and_empty(self):
		self.assertEqual(parse_mentions("issue #12, # tag, #[]"), [])
		self.assertEqual(parse_mentions(None), [])

	def test_scope_only_narrows(self):
		self.assertEqual(apply_scope(["A", "B"], []), ["A", "B"])
		self.assertEqual(apply_scope(["A", "B"], ["B"]), ["B"])
		# a mention can never grant a source the agent is not linked to
		self.assertEqual(apply_scope(["A", "B"], ["C"]), [])

	def test_current_run_scope_reads_the_run_prompt(self):
		flags = types.SimpleNamespace(huf_current_agent_run_id="RUN-S")
		db = MagicMock()
		db.get_value.return_value = "q #[Docs]"
		with patch.object(scope.frappe, "flags", flags), patch.object(scope.frappe, "db", db):
			self.assertEqual(scope.current_run_scope(), ["Docs"])
		with patch.object(scope.frappe, "flags", types.SimpleNamespace(huf_current_agent_run_id=None)):
			self.assertEqual(scope.current_run_scope(), [])
