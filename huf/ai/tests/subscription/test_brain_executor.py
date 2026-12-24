"""Connector turns: routing, permissions, failure messages and the API guard. No Redis or DB writes."""

import time
import unittest
from types import SimpleNamespace
from unittest import mock

import frappe

from huf.ai.subscription import agent_hooks
from huf.ai.subscription import executor as passthrough
from huf.ai.subscription.brain import context as brain_context
from huf.ai.subscription.brain import executor
from huf.ai.tests.subscription._tz_isolation import setUpModule, tearDownModule  # noqa: F401
from huf.api.v1.brains import endpoints
from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.errors import AuthorizationError, ConflictError, ValidationError

OWNER = "alice@example.com"
DONE = {"state": "done", "beat": None, "result": {"status": "success", "text": "hi", "usage": {"input_tokens": 3}}}


def _conversation(**changes):
	values = {
		"name": "CONV-1",
		"owner": OWNER,
		"subscription_provider_session_id": None,
		"subscription_provider_session_status": None,
		"subscription_runtime": None,
	}
	return SimpleNamespace(**{**values, **changes})


class BrainExecutorCase(unittest.TestCase):
	def setUp(self):
		self.runtime = SimpleNamespace(name="MAC", transport_type="Connector", timeout_seconds=60)
		self.runtime.check_tenancy = mock.Mock(return_value=True)
		self.broker = mock.Mock(wraps=None)
		self.broker.is_online.return_value = True
		self.broker.enqueue.return_value = "t1"
		self.broker.read.return_value = DONE
		self.broker.abort.side_effect = lambda _turn, state: state
		self.finish = mock.Mock(return_value=True)
		self.cancelled = mock.Mock(return_value=False)
		self.messages = mock.Mock()
		self.db = mock.MagicMock()
		self.knowledge = mock.Mock(return_value="facts")
		for patcher in (
			mock.patch.object(executor, "broker", self.broker),
			mock.patch.object(executor, "WAIT_POLL_SECONDS", 0),
			mock.patch.object(executor, "build_instructions", mock.Mock(return_value="be brief")),
			mock.patch.object(executor, "build_knowledge", self.knowledge),
			mock.patch.object(executor, "acting_as", mock.MagicMock()),
			mock.patch("huf.ai.run_control.is_run_cancelled", self.cancelled),
			mock.patch("huf.ai.agent.integration._guarded_finish_started_run", self.finish),
			mock.patch("huf.ai.conversation_manager.ConversationManager", self.messages),
			mock.patch.object(frappe, "db", self.db),
			mock.patch.object(frappe, "publish_realtime", mock.Mock()),
			mock.patch.object(frappe, "session", SimpleNamespace(user=OWNER)),
		):
			patcher.start()
			self.addCleanup(patcher.stop)

	def run_turn(self, conversation=None, **changes):
		values = {
			"agent_doc": SimpleNamespace(name="AGENT", agent_name="AGENT", model="MODEL"),
			"run_doc": SimpleNamespace(name="RUN-1", owner=OWNER),
			"conversation": conversation or _conversation(),
			"provider_doc": SimpleNamespace(name="PROVIDER", subscription_runtime="MAC"),
			"runtime": self.runtime,
			"prompt": "hello",
			"model_override": "haiku",
		}
		return executor.execute_brain_turn(**{**values, **changes})

	def request(self):
		return self.broker.enqueue.call_args.args[1]


class TestBrainTurn(BrainExecutorCase):
	def test_context_goes_to_the_run_owner_and_the_answer_is_stored(self):
		result = self.run_turn()
		self.assertEqual((result["success"], result["response"]), (True, "hi"))
		self.assertEqual(self.broker.enqueue.call_args.args[0], OWNER)
		request = self.request()
		self.assertEqual((request.instructions, request.knowledge, request.model), ("be brief", "facts", "haiku"))
		self.assertFalse(request.resume)
		self.assertEqual(self.finish.call_args.args, ("RUN-1", "Success"))
		self.assertEqual(self.finish.call_args.kwargs["input_tokens"], 3)
		self.messages.return_value.add_message.assert_called_once()

	def test_context_is_built_as_the_run_owner(self):
		self.run_turn()
		executor.acting_as.assert_called_once_with(OWNER)

	def test_first_turn_binds_the_session_and_the_next_one_resumes_it(self):
		self.run_turn()
		binding = self.db.set_value.call_args.args[2]
		self.assertEqual(binding["subscription_provider_session_id"], self.request().session_id)
		conversation = _conversation(**{k: v for k, v in binding.items() if k in vars(_conversation())})
		self.run_turn(conversation)
		self.assertTrue(self.request().resume)
		self.assertEqual(self.request().session_id, binding["subscription_provider_session_id"])

	def test_failed_first_turn_binds_nothing(self):
		self.broker.read.return_value = {**DONE, "result": {"status": "error", "error": "boom"}}
		self.assertFalse(self.run_turn()["success"])
		self.db.set_value.assert_not_called()

	def test_no_connector_fails_before_building_context(self):
		self.broker.is_online.return_value = False
		self.assertIn("huf connect claude", self.run_turn()["response"])
		self.broker.enqueue.assert_not_called()
		self.knowledge.assert_not_called()

	def test_guest_runs_are_refused(self):
		self.assertFalse(self.run_turn(run_doc=SimpleNamespace(name="RUN-1", owner="Guest"))["success"])
		self.broker.enqueue.assert_not_called()

	def test_someone_elses_conversation_is_refused_and_left_alone(self):
		self.broker.read.return_value = {
			**DONE,
			"result": {"status": "error", "error_code": "SUBSCRIPTION_SESSION_NOT_FOUND"},
		}
		for owner in ("bob@example.com", None):
			conversation = _conversation(
				owner=owner,
				subscription_provider_session_id="s1",
				subscription_provider_session_status="Active",
				subscription_runtime="MAC",
			)
			self.assertEqual(self.run_turn(conversation)["response"], executor.NOT_OWNER_MESSAGE)
		self.broker.enqueue.assert_not_called()
		self.knowledge.assert_not_called()
		self.db.set_value.assert_not_called()

	def test_live_events_go_to_the_run_owner_not_the_worker(self):
		frappe.session.user = "Administrator"
		self.run_turn()
		self.broker.is_online.return_value = False
		self.run_turn()
		calls = frappe.publish_realtime.call_args_list
		self.assertGreaterEqual(len(calls), 2)
		self.assertEqual({call.kwargs["user"] for call in calls}, {OWNER})

	def test_stop_cancels_the_turn(self):
		self.broker.read.return_value = {"state": "claimed", "beat": time.time(), "result": None}
		self.cancelled.return_value = True
		result = self.run_turn()
		self.broker.abort.assert_called_once_with("t1", "cancelled")
		self.assertEqual(self.finish.call_args.kwargs["error_message"], "Cancelled by user")
		self.assertFalse(result["success"])

	def test_silent_connector_ends_the_turn(self):
		self.broker.read.return_value = {"state": "claimed", "beat": time.time() - 60, "result": None}
		self.assertEqual(self.run_turn()["response"], executor.LOST_MESSAGE)
		self.broker.abort.assert_called_once_with("t1", "expired")

	def test_answer_that_lands_during_the_abort_is_kept(self):
		self.broker.read.side_effect = [{"state": "claimed", "beat": 0, "result": None}, DONE]
		self.broker.abort.side_effect = lambda *_args: "done"
		self.assertTrue(self.run_turn()["success"])

	def test_lost_session_closes_the_binding(self):
		self.broker.read.return_value = {
			**DONE,
			"result": {"status": "error", "error_code": "SUBSCRIPTION_SESSION_NOT_FOUND"},
		}
		conversation = _conversation(
			subscription_provider_session_id="s1",
			subscription_provider_session_status="Active",
			subscription_runtime="MAC",
		)
		self.assertEqual(self.run_turn(conversation)["response"], executor.SESSION_LOST_MESSAGE)
		self.assertEqual(self.db.set_value.call_args.args[2]["subscription_provider_session_status"], "Unavailable")

	def test_answer_for_a_run_that_already_ended_is_not_added(self):
		self.finish.return_value = False
		self.assertFalse(self.run_turn()["success"])
		self.messages.return_value.add_message.assert_not_called()

	def test_longest_wait_stays_below_the_job_limit(self):
		self.runtime.timeout_seconds = 5000
		self.run_turn()
		deadline = self.broker.enqueue.call_args.args[2]
		self.assertLess(deadline - time.time(), 600)


class TestRouting(BrainExecutorCase):
	def _execute(self):
		with mock.patch.object(frappe, "get_doc", return_value=self.runtime):
			return passthrough.SubscriptionPassthroughExecutor.execute(
				agent_doc=SimpleNamespace(name="AGENT", agent_name="AGENT", model="MODEL"),
				run_doc=SimpleNamespace(name="RUN-1", owner=OWNER),
				conversation=_conversation(),
				provider_doc=SimpleNamespace(name="PROVIDER", subscription_runtime="MAC"),
				prompt="hello",
			)

	def test_connector_runtime_never_builds_a_server_side_cli(self):
		with mock.patch.object(passthrough, "_build_adapter") as build:
			self.assertTrue(self._execute()["success"])
		build.assert_not_called()

	def test_runtime_access_is_checked_first(self):
		self.runtime.check_tenancy.return_value = False
		self.assertIn("not authorized", self._execute()["response"])
		self.broker.enqueue.assert_not_called()


class TestBilling(BrainExecutorCase):
	def test_a_refused_run_is_not_counted_as_an_api_run(self):
		self.runtime.check_tenancy.return_value = False
		documents = {
			"AI Provider": SimpleNamespace(name="PROVIDER", subscription_runtime="MAC"),
			"Agent Conversation": _conversation(),
			"Agent Run": SimpleNamespace(name="RUN-1", owner=OWNER),
			"Subscription Runtime": self.runtime,
		}
		with (
			mock.patch.object(frappe, "get_doc", side_effect=lambda doctype, _name: documents[doctype]),
			mock.patch.object(frappe, "get_cached_value", return_value="Subscription CLI"),
			mock.patch.object(frappe, "flags", SimpleNamespace()),
			mock.patch("huf.ai.agent.integration.set_current_budget"),
			mock.patch("huf.ai.agent.integration.RunBudget"),
			mock.patch("huf.ai.agent.integration._emit_run_lifecycle_event"),
			mock.patch("huf.ai.agent.integration.safe_commit"),
		):
			result = agent_hooks.run_passthrough_if_subscription(
				agent_doc=SimpleNamespace(name="AGENT", agent_name="AGENT", model="MODEL"),
				agent_name="AGENT",
				run_id="RUN-1",
				conversation_id="CONV-1",
				resolved_provider="PROVIDER",
				resolved_model="MODEL",
				resolved_model_name="MODEL",
				prompt="hello",
				files=None,
				skip_user_message=True,
				channel_id=None,
				external_id=None,
			)
		self.assertFalse(result["success"])
		stored = {}
		for call in self.db.set_value.call_args_list:
			self.assertEqual(call.args[:2], ("Agent Run", "RUN-1"))
			stored.update(call.args[2])
		self.assertEqual((stored["status"], stored["billing_mode"]), ("Failed", "subscription"))
		self.assertIsNotNone(stored["start_time"])  # without it the run is missing from "Last 24h"


class TestActingAs(unittest.TestCase):
	def test_user_is_switched_and_restored(self):
		session = SimpleNamespace(user="Administrator")
		with mock.patch.object(brain_context.frappe, "session", session), mock.patch.object(
			brain_context.frappe, "set_user"
		) as set_user:
			with self.assertRaises(RuntimeError), brain_context.acting_as(OWNER):
				raise RuntimeError
		self.assertEqual([c.args[0] for c in set_user.call_args_list], [OWNER, "Administrator"])


class TestEndpointGuards(unittest.TestCase):
	def _context(self, scopes, mode="all"):
		return RequestContext(
			user=OWNER,
			auth_mode=AuthMode.API_KEY,
			credential_scopes=scopes,
			credential_agent_restriction={"mode": mode, "agents": []},
		)

	def _call(self, handler, context, form, *args):
		with mock.patch.object(endpoints.frappe, "local", SimpleNamespace(form_dict=form)):
			return handler(context, *args)

	def test_only_an_explicitly_granted_key_may_connect(self):
		session = RequestContext(user=OWNER, auth_mode=AuthMode.SESSION)
		for context in (self._context(["agents:run"]), self._context(["brains:connect"], "selected"), session):
			with self.assertRaises(AuthorizationError):
				self._call(endpoints.handle_status, context, {})

	def test_api_key_login_on_the_computer_is_refused(self):
		form = {"brain": "claude", "auth_method": "api_key"}
		with self.assertRaises(ValidationError):
			self._call(endpoints.handle_connect, self._context(["brains:connect"]), form)

	def test_replaced_connector_is_told_why(self):
		with mock.patch.object(endpoints.broker, "touch", return_value="replaced"):
			with self.assertRaises(ConflictError) as caught:
				self._call(endpoints.handle_claim, self._context(["brains:connect"]), {"connector_id": "old"})
		self.assertEqual(caught.exception.details, {"reason": "replaced"})


if __name__ == "__main__":
	unittest.main()
