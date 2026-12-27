"""A first delivery racing its own redeliveries makes one Gateway Event and one processing hand-off (Q-44).

Each worker is a separate thread with its own database connection and transaction, as concurrent web workers are:
they all pass the "already stored?" read before any of them commits, so the unique ``idempotency_key`` index is what
decides. Exactly one worker must continue to processing; the others must answer ``duplicate`` (2xx to Meta).
"""

import threading
import traceback
import uuid
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai import gateway_service
from huf.ai.gateway_core.event_helpers import _idempotency_key

WORKERS = 12


class TestFirstDeliveryRace(IntegrationTestCase):
	def setUp(self):
		self.gateway = f"race-{uuid.uuid4().hex[:8]}"
		frappe.get_doc({"doctype": "Gateway", "gateway_name": self.gateway, "provider": "Telegram", "is_enabled": 0,
			"direct_policy": "Pairing"}).insert(ignore_permissions=True)
		frappe.db.commit()

	def tearDown(self):
		frappe.db.delete("Gateway Event", {"gateway": self.gateway})
		frappe.db.delete("Gateway", {"name": self.gateway})
		frappe.db.commit()

	def test_concurrent_first_deliveries_make_one_event(self):
		site, sites_path = frappe.local.site, frappe.local.sites_path
		mid = f"wamid.{uuid.uuid4().hex}"
		barrier = threading.Barrier(WORKERS)
		results, errors, continued = [], [], []
		guard = threading.Lock()

		def fake_continue(event, *args, **kwargs):
			with guard:
				continued.append(event.name)
			return {"event_name": event.name, "status": "Queued"}

		def worker():
			frappe.init(site=site, sites_path=sites_path)
			frappe.connect()
			try:
				frappe.set_user("Administrator")
				barrier.wait(timeout=30)
				result = gateway_service.ingest_gateway_event(
					self.gateway, mid, {"sender_id": "1", "conversation_id": "1", "message_text": "hi"}, verified_sender=True
				)
				frappe.db.commit()
				with guard:
					results.append(result)
			except Exception:  # reported below
				frappe.db.rollback()
				with guard:
					errors.append(traceback.format_exc())
			finally:
				frappe.destroy()

		with (
			patch.object(gateway_service, "_continue_ingest", side_effect=fake_continue),
			patch.object(gateway_service, "_track_conversation_inbound"),
		):
			threads = [threading.Thread(target=worker) for _ in range(WORKERS)]
			for t in threads:
				t.start()
			for t in threads:
				t.join(timeout=120)

		self.assertEqual(errors, [], "\n".join(errors))
		self.assertEqual(len(results), WORKERS)
		self.assertEqual(frappe.db.count("Gateway Event", {"idempotency_key": _idempotency_key(self.gateway, mid)}), 1)
		self.assertEqual(len(continued), 1)
		self.assertEqual(sum(1 for r in results if r.get("duplicate")), WORKERS - 1)
