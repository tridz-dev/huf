# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Q-68: an app can follow its own rule runs (started by a record, a timed wait or a schedule).

Such runs have no gateway message, so their ``flow_run.*`` events carried neither ``bundle`` nor ``gateway`` and the feed
could not select them. They now carry the bundle that manages the flow (and the gateway the run descends from, when
there is one), and the feed and stream take ``flow=`` (names or a ``prefix*``).
"""

from __future__ import annotations

import json

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.events import feed, producers
from huf.ai.events.access import Viewer
from huf.ai.events.tests.test_events_outbox import _ctx
from huf.api.v1.errors import ValidationError
from huf.api.v1.events import handlers as endpoint

BUNDLE = "evt/rules/live"


def _run(name, flow, payload=None, gateway_event=None):
	return frappe._dict({"name": name, "flow_id": flow, "status": "Running", "gateway_event": gateway_event,
		"trigger_payload": json.dumps(payload or {"_trigger": {"doctype": "HF X", "event": "on_update"}})})


class TestRuleRunEvents(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		frappe.db.delete("Huf Event")
		frappe.local.form_dict = frappe._dict()
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(lambda: setattr(frappe.local, "form_dict", frappe._dict()))
		for flow in ("evt.rules.r.remind", "evt.rules.r.notify"):
			frappe.get_doc({"doctype": "Huf Config Resource", "kind": "Flow", "resource_name": flow, "bundle": BUNDLE,
				"doctype_name": "Flow Definition", "docname": flow, "content_hash": "h"}).insert(ignore_permissions=True)

	def _list(self, **form):
		frappe.local.form_dict = frappe._dict(form)
		return endpoint.handle_list_events(_ctx())["items"]

	def test_a_record_started_run_carries_its_bundle(self):
		producers.on_flow_event(_run("evt-rr-1", "evt.rules.r.remind"), "flow_completed", {"node_id": "end"})
		(item,) = self._list(types="flow_run.completed")
		self.assertEqual((item["bundle"], item["gateway"], item["flow"]), (BUNDLE, None, "evt.rules.r.remind"))
		self.assertEqual([i["correlation"]["run_id"] for i in self._list(bundle=BUNDLE)], ["evt-rr-1"])

	def test_a_run_that_descends_from_a_gateway_names_it(self):
		payload = {"_trigger": {"doctype": "HF X", "event": "on_update", "origin": {"gateway": "evt-gw-r", "run": "parent"}}}
		producers.on_flow_event(_run("evt-rr-2", "evt.rules.r.notify", payload), "flow_completed", {"node_id": "end"})
		(item,) = self._list(gateway="evt-gw-r")
		self.assertEqual((item["bundle"], item["correlation"]["run_id"]), (BUNDLE, "evt-rr-2"))

	def test_a_flow_no_bundle_manages_has_none(self):
		producers.on_flow_event(_run("evt-rr-3", "evt.other.flow"), "flow_completed", {"node_id": "end"})
		(item,) = self._list(types="flow_run.completed")
		self.assertIsNone(item["bundle"])

	def test_the_feed_filters_by_flow_name_or_prefix(self):
		for run, flow in (("a", "evt.rules.r.remind"), ("b", "evt.rules.r.notify"), ("c", "evt.other.flow"), ("d", "evtXrules.r.x")):
			producers.on_flow_event(_run(f"evt-rr-{run}", flow), "flow_completed", {"node_id": "end"})
		runs = lambda items: [i["correlation"]["run_id"] for i in items]  # noqa: E731
		self.assertEqual(runs(self._list(flow="evt.rules.r.notify")), ["evt-rr-b"])
		self.assertEqual(runs(self._list(flow="evt.rules.*")), ["evt-rr-a", "evt-rr-b"])  # "." is literal, not a wildcard
		self.assertEqual(runs(self._list(flow="evt.other.flow,evt.rules.r.remind")), ["evt-rr-a", "evt-rr-c"])
		self.assertEqual(runs(self._list(flow="evt.other.*,evt.rules.r.notify")), ["evt-rr-b", "evt-rr-c"])
		items, _cursor, _more = feed.fetch(Viewer("Administrator"), 0, flow="evt.rules.r.*")
		self.assertEqual(runs(items), ["evt-rr-a", "evt-rr-b"])

	def test_a_too_short_or_odd_prefix_is_refused(self):
		for bad in ("ab*", "*", "evt.*.x*"):
			with self.subTest(bad=bad), self.assertRaises(ValidationError):
				feed.parse_flows(bad)
		self.assertEqual(feed.parse_flows("a.b, wf.x.*"), (["a.b"], ["wf.x."]))
		self.assertEqual(feed.parse_flows(None), ([], []))

	def test_the_stream_takes_the_same_flow_filter(self):
		producers.on_flow_event(_run("evt-rr-s1", "evt.rules.r.remind"), "flow_completed", {"node_id": "end"})
		producers.on_flow_event(_run("evt-rr-s2", "evt.other.flow"), "flow_completed", {"node_id": "end"})
		frames = list(endpoint._stream(Viewer("Administrator"), 0, None, None, None, 0, feed.parse_flows("evt.rules.*")))
		self.assertEqual(len(frames), 1)
		self.assertIn("evt-rr-s1", frames[0])
