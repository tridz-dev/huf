"""Executor registration seam (T05-PR0): ``engine.register_executor`` and the built-in table it replaced.

No behaviour change is intended: the built-in executor table must keep exactly the same keys, in the same
order, pointing at the same functions as before the seam existed, and new types registered through the
seam must dispatch through ``_execute_node``.

Run: bench --site <site> run-tests --app huf --module huf.ai.flow.tests.test_flow_executor_registration
"""

from types import SimpleNamespace
from unittest.mock import patch

from frappe.tests import IntegrationTestCase

from huf.ai.flow import engine

# The built-in node types in registration order, as shipped before the seam (order is observable via _NODE_TYPES).
_EXPECTED_BUILTIN_TYPES = (
	"trigger.webhook",
	"trigger.schedule",
	"trigger.unset",
	"trigger.doc-event",
	"trigger.gateway",
	"trigger.whatsapp",
	"trigger.telegram",
	"agent.run",
	"tool.call",
	"router.llm",
	"router.decision",
	"split",
	"human.approval",
	"condition",
	"transform",
	"foreach",
	"parallel",
	"validate",
	"output",
	"state.get",
	"state.set",
	"state.delete",
	"doc.create",
	"code.run",
	"wait",
	"stop",
	"member.set",
	"send.message",
	"doc.get",
	"doc.update",
	"flow.call",
	"knowledge.search",
	"handoff",
	"llm.extract",
)


def _noop_executor(flow_run, node, config, settings):
	return {"status": "success", "output": {"noop": True}}


def _other_executor(flow_run, node, config, settings):
	return {"status": "success", "output": {"other": True}}


class TestExecutorTableUnchanged(IntegrationTestCase):
	"""Regression: moving the table behind the seam must not change what is registered."""

	def test_builtin_types_and_order_are_unchanged(self):
		self.assertEqual(engine._NODE_TYPES, _EXPECTED_BUILTIN_TYPES)
		self.assertEqual(tuple(engine._NODE_EXECUTORS), _EXPECTED_BUILTIN_TYPES)

	def test_gateway_whatsapp_telegram_alias_the_webhook_passthrough(self):
		for node_type in ("trigger.gateway", "trigger.whatsapp", "trigger.telegram"):
			self.assertIs(engine._NODE_EXECUTORS[node_type], engine._exec_trigger_webhook, node_type)

	def test_existing_executors_keep_their_functions(self):
		self.assertIs(engine._NODE_EXECUTORS["stop"], engine._exec_stop)
		self.assertIs(engine._NODE_EXECUTORS["output"], engine._exec_output)
		self.assertIs(engine._NODE_EXECUTORS["wait"], engine.exec_wait)
		self.assertIs(engine._NODE_EXECUTORS["handoff"], engine._exec_handoff)
		self.assertIs(engine._NODE_EXECUTORS["llm.extract"], engine._exec_llm_extract)


class TestRegisterExecutor(IntegrationTestCase):
	def test_registers_new_type_in_table(self):
		with patch.dict(engine._NODE_EXECUTORS, clear=False):
			engine.register_executor("test.noop", _noop_executor)
			self.assertIs(engine._NODE_EXECUTORS["test.noop"], _noop_executor)
		self.assertNotIn("test.noop", engine._NODE_EXECUTORS)

	def test_registering_existing_type_replaces_its_executor(self):
		original = engine._NODE_EXECUTORS["stop"]
		with patch.dict(engine._NODE_EXECUTORS, clear=False):
			engine.register_executor("stop", _other_executor)
			self.assertIs(engine._NODE_EXECUTORS["stop"], _other_executor)
		self.assertIs(engine._NODE_EXECUTORS["stop"], original)

	def test_registration_does_not_touch_other_entries(self):
		before = dict(engine._NODE_EXECUTORS)
		with patch.dict(engine._NODE_EXECUTORS, clear=False):
			engine.register_executor("test.noop", _noop_executor)
			after = {k: v for k, v in engine._NODE_EXECUTORS.items() if k != "test.noop"}
		self.assertEqual(after, before)

	def test_register_returns_none(self):
		with patch.dict(engine._NODE_EXECUTORS, clear=False):
			self.assertIsNone(engine.register_executor("test.noop", _noop_executor))


class TestExecuteNodeDispatch(IntegrationTestCase):
	"""``_execute_node`` dispatches through the table, so a seam-registered type runs its executor."""

	def _run(self, node_type, flow_run=None):
		node = {"id": "n1", "type": node_type, "config": {"k": "v"}}
		with (
			patch.object(engine, "is_turned_off", return_value=False),
			patch.object(engine.test_gate, "is_test_run", return_value=False),
		):
			return engine._execute_node(flow_run, node, {})

	def test_registered_type_dispatches_to_its_executor(self):
		calls = []
		# A run document stand-in: _step_span records its span count as an attribute on the run, so a bare str no longer works.
		run = SimpleNamespace()

		def recorder(flow_run, node, config, settings):
			calls.append((flow_run, node["id"], config))
			return {"status": "success", "output": "ok"}

		with patch.dict(engine._NODE_EXECUTORS, clear=False):
			engine.register_executor("test.recorder", recorder)
			result = self._run("test.recorder", flow_run=run)

		# The engine adds a "trace" entry to a step result; the executor's own keys must come through unchanged.
		self.assertEqual({k: v for k, v in result.items() if k != "trace"}, {"status": "success", "output": "ok"})
		self.assertEqual(calls, [(run, "n1", {"k": "v"})])

	def test_builtin_type_still_dispatches_to_builtin(self):
		with patch.dict(engine._NODE_EXECUTORS, clear=False):
			engine.register_executor("stop", _other_executor)
			result = self._run("stop")
		self.assertEqual(result, {"status": "success", "output": {"other": True}})

	def test_unregistered_dotted_type_fails_the_step_not_the_run(self):
		# A dotted id that is not a built-in is treated as an app step type that is no longer available.
		result = self._run("test.does-not-exist")
		self.assertEqual(result["status"], "failed")
		self.assertIn("no longer available", result["error"])

	def test_unknown_undotted_type_still_throws(self):
		with self.assertRaises(Exception) as ctx:
			self._run("nodotnode")
		self.assertIn("Unknown node type", str(ctx.exception))
