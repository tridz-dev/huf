"""SSE tail slots (Q-50b): streams beyond the caps replay and end at once instead of holding a web worker."""

import time
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.events import emit as emit_mod
from huf.ai.events.access import Viewer
from huf.api.v1 import sse_slots
from huf.api.v1.events import handlers as events_handlers


class TestSseSlots(IntegrationTestCase):
	def setUp(self):
		self.key = frappe.cache.make_key(sse_slots._LEASES)
		frappe.cache.delete(self.key)
		self.addCleanup(frappe.cache.delete, self.key)
		self.conf = patch.dict(frappe.conf, {sse_slots.SITE_CAP_KEY: 3, sse_slots.USER_CAP_KEY: 2})
		self.conf.start()
		self.addCleanup(self.conf.stop)

	def test_user_and_site_caps(self):
		a1, a2 = sse_slots.acquire("a@x", 10), sse_slots.acquire("a@x", 10)
		self.assertTrue(a1 and a2)
		self.assertIsNone(sse_slots.acquire("a@x", 10))  # per-user cap
		b1 = sse_slots.acquire("b@x", 10)
		self.assertTrue(b1)
		self.assertIsNone(sse_slots.acquire("c@x", 10))  # site cap
		sse_slots.release(a1)
		self.assertTrue(sse_slots.acquire("c@x", 10))
		self.assertEqual(frappe.cache.zcard(self.key), 3)  # refused tries left nothing behind

	def test_expired_leases_are_dropped(self):
		frappe.cache.zadd(self.key, {"a@x\x00old1": time.time() - 1, "a@x\x00old2": time.time() - 1})
		self.assertTrue(sse_slots.acquire("a@x", 10))
		self.assertEqual(frappe.cache.zcard(self.key), 1)

	def test_default_site_cap_follows_workers(self):
		with patch.dict(frappe.conf, {sse_slots.SITE_CAP_KEY: None, "gunicorn_workers": 9}):
			frappe.conf.pop(sse_slots.SITE_CAP_KEY)
			self.assertEqual(sse_slots.site_cap(), 2)
		with patch.dict(frappe.conf, {sse_slots.SITE_CAP_KEY: None, "gunicorn_workers": 2}):
			frappe.conf.pop(sse_slots.SITE_CAP_KEY)
			self.assertEqual(sse_slots.site_cap(), 1)

	def test_redis_error_fails_closed(self):
		with patch.object(frappe.cache, "zadd", side_effect=ConnectionError):
			self.assertIsNone(sse_slots.acquire("a@x", 10))

	def test_bounded_stream_tails_with_a_slot_and_releases_it(self):
		seen = []

		def stream(tail):
			seen.append(tail)
			yield "x"

		self.assertEqual(list(sse_slots.bounded("a@x", stream, 55)), ["x"])
		self.assertEqual(seen, [55])
		self.assertEqual(frappe.cache.zcard(self.key), 0)

	def test_without_a_slot_the_stream_replays_and_ends_with_retry(self):
		with patch.dict(frappe.conf, {sse_slots.SITE_CAP_KEY: 0}):
			emit_mod.emit("config.applied", "bundle", "sse/slots", bundle="sse/slots")
			chunks = list(
				sse_slots.bounded(
					"Administrator",
					lambda tail: events_handlers._stream(Viewer("Administrator"), 0, None, "sse/slots", None, tail),
					55,
				)
			)
		self.assertTrue(chunks[0].startswith("id: "))
		self.assertEqual(chunks[-1], sse_slots.BUSY)
		self.assertTrue(chunks[-1].startswith("retry: "))
