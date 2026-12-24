"""Broker tests against the bench's real Redis: every transition is a Lua script."""

import json
import threading
import time
import unittest
import uuid
from unittest import mock

from huf.ai.subscription.brain import broker
from huf.ai.subscription.brain.types import BrainTurnRequest
from huf.ai.subscription.types import SubscriptionTurnRequest

ANSWER = {"status": "success", "text": "hello"}


def _request(**changes):
	values = {
		"run_id": f"RUN-{uuid.uuid4().hex}",
		"conversation_id": "CONV-1",
		"prompt": "hi",
		"instructions": "be brief",
		"knowledge": "facts",
		"session_id": str(uuid.uuid4()),
		"resume": False,
		"model": "haiku",
		"timeout_seconds": 60,
	}
	return BrainTurnRequest(**{**values, **changes})


class TestBrainTurnRequest(unittest.TestCase):
	def test_carries_context_that_the_closed_request_cannot(self):
		closed = set(SubscriptionTurnRequest.__dataclass_fields__)
		self.assertFalse({"instructions", "knowledge"} & closed)
		self.assertEqual(_request().to_dict()["instructions"], "be brief")

	def test_required_values(self):
		for change in ({"prompt": " "}, {"session_id": ""}, {"timeout_seconds": 0}):
			with self.assertRaises(ValueError):
				_request(**change)


class TestBroker(unittest.TestCase):
	requires_site = True

	def setUp(self):
		self.user = f"brain-{uuid.uuid4().hex}@example.com"
		self.connector = broker.connect(self.user, {"brain": "claude"})

	def tearDown(self):
		client = broker._client()
		client.delete(broker._key("presence", self.user), broker._key("queue", self.user))

	def _enqueue(self, seconds=60, **changes):
		return broker.enqueue(self.user, _request(**changes), time.time() + seconds)

	def _claim(self):
		return broker.claim(self.user, self.connector)

	def test_turn_goes_to_the_connector_and_the_answer_comes_back(self):
		turn_id = self._enqueue()
		turn = self._claim()
		self.assertEqual((turn["turn_id"], turn["prompt"], turn["knowledge"]), (turn_id, "hi", "facts"))
		self.assertEqual(broker.read(turn_id)["state"], "claimed")
		self.assertEqual(broker.finish(self.user, turn_id, turn["claim"], ANSWER), "accepted")
		self.assertEqual((broker.read(turn_id)["state"], broker.read(turn_id)["result"]), ("done", ANSWER))

	def test_oldest_turn_first_and_each_only_once(self):
		first, second = self._enqueue(), self._enqueue()
		self.assertEqual([self._claim()["turn_id"], self._claim()["turn_id"]], [first, second])
		self.assertIsNone(self._claim())

	def test_context_is_dropped_from_redis_once_claimed(self):
		turn_id = self._enqueue()
		self._claim()
		self.assertIsNone(broker._client().hget(broker._key("turn", turn_id), "request"))

	def test_another_user_cannot_claim_beat_or_finish(self):
		turn_id = self._enqueue()
		other = f"other-{uuid.uuid4().hex}@example.com"
		other_connector = broker.connect(other, {})
		self.addCleanup(broker._client().delete, broker._key("presence", other))
		self.assertIsNone(broker.claim(other, other_connector))
		claim = self._claim()["claim"]
		self.assertIsNone(broker.beat(other, turn_id, claim))
		self.assertEqual(broker.finish(other, turn_id, claim, ANSWER), "unknown")
		self.assertEqual(broker.read(turn_id)["state"], "claimed")

	def test_wrong_claim_token_is_refused(self):
		turn_id = self._enqueue()
		self._claim()
		self.assertEqual(broker.finish(self.user, turn_id, "guess", ANSWER), "unknown")
		self.assertIsNone(broker.beat(self.user, turn_id, "guess"))

	def test_duplicate_result_does_not_replace_the_first(self):
		turn_id = self._enqueue()
		claim = self._claim()["claim"]
		broker.finish(self.user, turn_id, claim, ANSWER)
		again = broker.finish(self.user, turn_id, claim, {"status": "success", "text": "changed"})
		self.assertEqual(again, "duplicate")
		self.assertEqual(broker.read(turn_id)["result"], ANSWER)

	def test_result_after_cancel_is_dropped(self):
		turn_id = self._enqueue()
		claim = self._claim()["claim"]
		self.assertEqual(broker.abort(turn_id, "cancelled"), "cancelled")
		self.assertEqual(broker.beat(self.user, turn_id, claim), "cancelled")
		self.assertEqual(broker.finish(self.user, turn_id, claim, ANSWER), "cancelled")
		self.assertIsNone(broker.read(turn_id)["result"])

	def test_cancelled_queued_turn_is_never_handed_out(self):
		turn_id = self._enqueue()
		broker.abort(turn_id, "cancelled")
		self.assertIsNone(self._claim())

	def test_late_result_is_dropped(self):
		turn_id = self._enqueue(seconds=1)
		claim = self._claim()["claim"]
		time.sleep(1.1)
		self.assertEqual(broker.finish(self.user, turn_id, claim, ANSWER), "late")

		expired = self._enqueue()
		claim = self._claim()["claim"]
		broker.abort(expired, "expired")
		self.assertEqual(broker.finish(self.user, expired, claim, ANSWER), "late")
		self.assertIsNone(broker.read(expired)["result"])

	def test_overdue_queued_turn_is_not_claimed(self):
		self._enqueue(seconds=-1)
		self.assertIsNone(self._claim())

	def test_abort_after_the_answer_keeps_the_answer(self):
		turn_id = self._enqueue()
		broker.finish(self.user, turn_id, self._claim()["claim"], ANSWER)
		self.assertEqual(broker.abort(turn_id, "expired"), "done")
		self.assertEqual(broker.read(turn_id)["result"], ANSWER)

	def test_a_recovered_run_cancels_its_earlier_turn(self):
		first = self._enqueue(run_id="RUN-same")
		second = self._enqueue(run_id="RUN-same")
		self.addCleanup(broker._client().delete, broker._key("run", "RUN-same"))
		self.assertEqual(broker.read(first)["state"], "cancelled")
		self.assertEqual(self._claim()["turn_id"], second)

	def test_time_left_limits_the_claimed_timeout(self):
		self._enqueue(seconds=10)
		self.assertLessEqual(self._claim()["timeout_seconds"], 10)

	def test_waiting_claim_picks_up_a_new_turn(self):
		client, queue, turn = broker._client(), broker._key("queue", self.user), broker._key("turn", "late1")
		self.addCleanup(client.delete, turn)
		fields = {
			"state": "queued",
			"user": self.user,
			"deadline": time.time() + 60,
			"request": json.dumps(_request().to_dict()),
		}

		def push():
			# Written directly: frappe.local is not bound in this thread.
			time.sleep(0.5)
			client.hset(turn, mapping=fields)
			client.rpush(queue, "late1")

		thread = threading.Thread(target=push)
		thread.start()
		found = broker.claim(self.user, self.connector, wait=5)
		thread.join()
		self.assertEqual(found["turn_id"], "late1")

	def _wait_in_other_slots(self, *users, expires_in=30):
		"""Use a waiting list of our own, so that connectors on the same bench do not matter."""
		client, real_key, name = broker._client(), broker._key, uuid.uuid4().hex
		patcher = mock.patch.object(broker, "_key", lambda *p: real_key("waiting", name) if p == ("waiting",) else real_key(*p))
		patcher.start()
		self.addCleanup(patcher.stop)
		waiting = broker._key("waiting")
		self.addCleanup(client.delete, waiting)
		for user in users:
			client.zadd(waiting, {user: time.time() + expires_in})
		return waiting

	def _seconds(self, wait):
		started = time.monotonic()
		self.assertIsNone(broker.claim(self.user, self.connector, wait=wait))
		return time.monotonic() - started

	def test_a_user_has_one_waiting_claim(self):
		waiting = self._wait_in_other_slots(self.user)
		self.assertLess(self._seconds(5), 1)
		self.assertIsNotNone(broker._client().zscore(waiting, self.user))  # still held by the first claim

	def test_waiting_claims_are_limited_for_the_whole_site(self):
		self._wait_in_other_slots(*(f"u{n}" for n in range(broker.MAX_WAITING_CLAIMS)))
		self.assertLess(self._seconds(5), 1)
		with mock.patch.dict(broker.frappe.conf, {broker.MAX_WAITING_CLAIMS_CONF: broker.MAX_WAITING_CLAIMS + 1}):
			self.assertGreaterEqual(self._seconds(1), 1)

	def test_a_turn_is_handed_out_even_when_no_claim_may_wait(self):
		self._wait_in_other_slots(self.user)
		turn_id = self._enqueue()
		self.assertEqual(broker.claim(self.user, self.connector, wait=5)["turn_id"], turn_id)

	def test_a_waiting_slot_is_given_back(self):
		waiting = self._wait_in_other_slots(self.user, expires_in=-1)  # left behind by a killed worker
		self.assertGreaterEqual(self._seconds(1), 1)
		self.assertEqual(broker._client().zcard(waiting), 0)

	def test_presence(self):
		self.assertTrue(broker.is_online(self.user))
		self.assertEqual(broker.touch(self.user, self.connector), "online")
		newer = broker.connect(self.user, {})
		self.assertEqual(broker.touch(self.user, self.connector), "replaced")
		self.assertFalse(broker.disconnect(self.user, self.connector))
		self.assertTrue(broker.disconnect(self.user))
		self.assertEqual(broker.touch(self.user, newer), "disconnected")
		self.assertFalse(broker.is_online(self.user))
		broker._client().delete(broker._key("presence", self.user))
		self.assertEqual(broker.touch(self.user, newer), "expired")


if __name__ == "__main__":
	unittest.main()
