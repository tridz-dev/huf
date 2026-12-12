# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""LTO follow-up: a broadcast sends a limited-time-offer template with a per-broadcast expiry.

End-to-end against a REAL bench database, through the real whitelisted broadcast API as a Gateway-write user, with a
fake Graph (the HTTP post of the bridge is replaced; ``requests`` is blocked; recipients outside the fictional
allow-list ``44 7700 900xxx`` hard-fail). Reuses the G2 fixtures. Run this module alone on the bench.
"""

from __future__ import annotations

import json
import time as real_time
import unittest
from unittest.mock import patch

import frappe

from huf.ai.gateway_adapters import whatsapp_bridge as bridge
from huf.ai.gateway_adapters.whatsapp_template_parts import limited_offer as lto_parts
from huf.ai.whatsapp.broadcast import api as bapi, api_read, runner
from huf.ai.whatsapp.tests.test_whatsapp_broadcast_e2e_scenarios import (  # noqa: F401 - module fixtures
	B, STATE, WRITER, G2Case, _template, as_user, meta, num, setUpModule, tearDownModule,
)

MIN_MS = 60_000
IMG = "https://cdn.example/lto.png"
LTO_COMPS = [
	{"type": "HEADER", "format": "IMAGE"},
	{"type": "limited_time_offer", "limited_time_offer": {"text": "Sale ends", "has_expiration": True}},
	{"type": "BODY", "text": "Hello {{1}}, here is your update."},
	{"type": "BUTTONS", "buttons": [{"type": "COPY_CODE", "example": "SAVE25"}]},
]
NOEXP_COMPS = [dict(c) for c in LTO_COMPS]
NOEXP_COMPS[1] = {"type": "limited_time_offer", "limited_time_offer": {"text": "Sale", "has_expiration": False}}
EXTRAS: dict[str, list] = {}


class FakeClock:
	"""Stands in for ``time`` inside the LTO module: every Graph post moves it on, so per-recipient resolution shows."""

	def __init__(self):
		self.now = real_time.time()

	def time(self):
		return self.now


def _fake_extra(account, template):
	comps = EXTRAS.get(template)
	return {"components_json": comps, "parameter_format": "POSITIONAL"} if comps else None


class LtoBroadcastCase(G2Case):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		for name, comps in (("g2e2e_lto", LTO_COMPS), ("g2e2e_lto_noexp", NOEXP_COMPS)):
			docname = f"{name}-en"
			if not frappe.db.exists("WhatsApp Templates", docname):
				_template(name, "MARKETING")
			frappe.db.set_value("WhatsApp Templates", docname, {"header_type": "IMAGE", "sample": IMG})
			EXTRAS[docname] = comps
		frappe.db.commit()

	def setUp(self):
		super().setUp()
		patch.dict(frappe.conf).start()
		frappe.conf.pop("wa_outbound_allowlist", None)  # this bench's real allow-list is the owner's number; the stub allow-list guards instead
		patch.object(bridge, "_get_extra", _fake_extra).start()
		self.clock = FakeClock()
		patch.object(lto_parts, "time", self.clock).start()

	def mk_lto(self, lto, template="g2e2e_lto", **kw):
		return self.mk(template, header_params=json.dumps({"type": "image", "link": IMG}), limited_time_offer=lto, **kw)

	def send_all(self, b, count):
		with meta("GREEN", None):
			started = self.start(b, count=count, override=self.codes(self.preview(b)["limits"]["warnings"]))
			self.assertTrue(started.get("success"), started)
			for _ in range(count + 2):
				self.tick(b)
		return started

	def codes(self, rows):
		return sorted(r["code"] for r in rows)

	def lto_param(self, call):
		comps = call["payload"]["template"]["components"]
		found = [c for c in comps if c.get("type") == "limited_time_offer"]
		return [c["parameters"][0]["limited_time_offer"]["expiration_time_ms"] for c in found]


class TestBroadcastLtoConfig(LtoBroadcastCase):
	def test_create_stores_and_shows_the_config(self):
		cfg = {"expires_in_minutes": 120}
		b = self.mk_lto(cfg)
		self.assertEqual(json.loads(frappe.db.get_value(B, b, "limited_time_offer")), cfg)
		with as_user(WRITER):
			shown = api_read.get_broadcast(broadcast=b)
		self.assertEqual(shown["broadcast"]["limited_time_offer"], cfg)

	def test_invalid_configs_are_refused_at_create(self):
		past = real_time.strftime("%Y-%m-%dT%H:%M:%S+00:00", real_time.gmtime(real_time.time() - 3600))
		bad = [
			{"expires_at": past},
			{"expires_in_minutes": 366 * 24 * 60 + 5},
			{"expires_in_minutes": -3},
			{"expires_in_minutes": 5, "expires_at": "2099-01-01T00:00:00Z"},
			{"expiration_time_ms": int(real_time.time() * 1000) + MIN_MS},
			"soon", [1], {"nonsense": 1},
		]
		for cfg in bad:
			with self.subTest(cfg=cfg), as_user(WRITER):
				out = bapi.create_broadcast(gateway=self.gw, template="g2e2e_lto", title="bad", language_code="en", limited_time_offer=json.dumps(cfg))
				self.assertEqual(out.get("error"), "invalid_params", out)
		self.assertFalse(frappe.db.exists(B, {"title": "bad"}))

	def test_config_on_a_plain_or_no_expiry_template_is_refused(self):
		for template in ("g2e2e_util", "g2e2e_lto_noexp"):
			with self.subTest(template=template), as_user(WRITER):
				out = bapi.create_broadcast(gateway=self.gw, template=template, title="x", language_code="en", limited_time_offer=json.dumps({"expires_in_minutes": 60}))
				self.assertEqual(out.get("error"), "invalid_params", out)

	def test_update_sets_and_clears_on_a_draft(self):
		b = self.mk_lto(None)
		with as_user(WRITER):
			self.assertTrue(bapi.update_broadcast(broadcast=b, limited_time_offer=json.dumps({"expires_in_minutes": 30}))["success"])
			self.assertEqual(json.loads(frappe.db.get_value(B, b, "limited_time_offer")), {"expires_in_minutes": 30})
			self.assertEqual(bapi.update_broadcast(broadcast=b, limited_time_offer=json.dumps({"expires_in_minutes": 0}))["error"], "invalid_params")
			self.assertTrue(bapi.update_broadcast(broadcast=b, limited_time_offer="")["success"])
		self.assertFalse(frappe.db.get_value(B, b, "limited_time_offer"))

	def test_missing_expiry_blocks_the_start_preview(self):
		b = self.ready(2, template="g2e2e_lto", base=300, header_params=json.dumps({"type": "image", "link": IMG}))
		with meta("GREEN", None):
			blocking = self.preview(b)["limits"]["blocking"]
		self.assertIn("missing_params", self.codes(blocking))
		self.assertIn("limited_time_offer", json.dumps(blocking))
		self.assertEqual(self.graph.calls, [])


class TestBroadcastLtoSend(LtoBroadcastCase):
	def test_relative_expiry_is_resolved_per_recipient_at_send_time(self):
		b = self.mk_lto({"expires_in_minutes": 120})
		self.add(b, [num(310), num(311), num(312)])
		self.attest(b)
		self.graph.on_post = lambda n, to: setattr(self.clock, "now", self.clock.now + 600)  # 10 minutes pass per send
		start = self.clock.now
		self.send_all(b, 3)
		self.assertEqual(len(self.graph.calls), 3)
		got = [self.lto_param(c) for c in self.graph.calls]
		self.assertTrue(all(len(g) == 1 for g in got), got)
		expiries = sorted(g[0] for g in got)
		self.assertEqual(expiries[1] - expiries[0], 10 * MIN_MS)
		self.assertEqual(expiries[2] - expiries[1], 10 * MIN_MS)
		self.assertEqual(expiries[0], int(start * 1000) + 120 * MIN_MS)
		for c in self.graph.calls:  # the Graph body is the real thing: header, body and limited_time_offer
			types = [x["type"] for x in c["payload"]["template"]["components"]]
			self.assertEqual(types, ["header", "body", "limited_time_offer"])
		self.assertEqual(sorted(r["status"] for r in self.rows(b)), ["sent"] * 3)

	def test_absolute_expiry_goes_out_unchanged(self):
		target = int(self.clock.now) + 3 * 3600
		iso = frappe.utils.convert_utc_to_system_timezone(frappe.utils.get_datetime(None).utcfromtimestamp(target)).isoformat()
		b = self.mk_lto({"expires_at": iso})
		self.add(b, [num(320)])
		self.attest(b)
		self.send_all(b, 1)
		self.assertEqual(self.lto_param(self.graph.calls[0]), [target * 1000])

	def test_an_absolute_expiry_that_passed_before_sending_is_never_sent(self):
		target = int(self.clock.now) + 3600
		b = self.mk_lto({"expires_at": real_time.strftime("%Y-%m-%dT%H:%M:%S+00:00", real_time.gmtime(target))})
		self.add(b, [num(330), num(331)])
		self.attest(b)
		with meta("GREEN", None):
			self.assertTrue(self.start(b, count=2, override=self.codes(self.preview(b)["limits"]["warnings"])).get("success"))
			self.clock.now += 2 * 3600  # the sender runs two hours later than planned
			for _ in range(4):
				self.tick(b)
		self.assertEqual(self.graph.calls, [])
		rows = self.rows(b)
		self.assertEqual([r["status"] for r in rows], ["failed", "failed"])
		self.assertIn("must be in the future", json.dumps(frappe.get_all("WhatsApp Broadcast Recipient", {"broadcast": b}, ["error_message"])))

	def test_a_broadcast_without_lto_config_sends_no_lto_component(self):
		b = self.ready(1, template="g2e2e_mkt", base=340)
		self.send_all(b, 1)
		self.assertEqual(self.lto_param(self.graph.calls[0]), [])
