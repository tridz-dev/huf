"""Every Graph send made by a flow step carries the step's node id as biz_opaque_callback_data."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.flow.tool_executor import tool_run_context
from huf.ai.gateway_adapters.whatsapp_parts import send_ref
from huf.ai.tools import whatsapp as wa_tool
from huf.ai.tools.invocation import RunContext


class TestSendRefPure(IntegrationTestCase):
	def test_apply_adds_the_ref_once_and_never_overwrites(self):
		self.assertEqual(send_ref.apply({"a": 1}), {"a": 1})
		with send_ref.step_ref("menu_send"):
			self.assertEqual(send_ref.apply({"a": 1})["biz_opaque_callback_data"], "menu_send")
			self.assertEqual(send_ref.apply({"biz_opaque_callback_data": "BCAST-1"})["biz_opaque_callback_data"], "BCAST-1")
		self.assertEqual(send_ref.current(), "")

	def test_a_long_ref_is_cut_to_metas_limit(self):
		with send_ref.step_ref("x" * 400):
			self.assertEqual(len(send_ref.current()), send_ref.MAX_REF_CHARS)


class TestGraphPostLayers(IntegrationTestCase):
	def test_bridge_and_typed_posts_carry_the_step(self):
		from huf.ai.gateway_adapters import whatsapp_bridge as bridge

		seen = []

		def http_post(url, json=None, headers=None, timeout=None):
			seen.append(json)
			res = MagicMock(status_code=200)
			res.json.return_value = {"messages": [{"id": "wamid.Y"}]}
			return res

		acct = {"url": "http://g.test", "version": "v1", "phone_id": "1", "token": "t"}
		with patch("huf.ai.whatsapp.account_events.send_refusal", return_value=None), send_ref.step_ref("pay_link"):
			bridge._graph_post(acct, {"type": "text"}, http_post)
			bridge._post_typed_message(acct, {"type": "interactive"}, http_post)
		self.assertEqual([p["biz_opaque_callback_data"] for p in seen], ["pay_link", "pay_link"])


class TestDirectSendCarriesTheStep(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")

	def _post(self):
		res = MagicMock(status_code=200)
		res.json.return_value = {"messages": [{"id": "wamid.X"}]}
		return res

	def _patched(self):
		return (
			patch.object(wa_tool, "_resolve_bridge_account", return_value=None),
			patch.object(wa_tool, "_get_whatsapp_credentials", return_value=("123", "tok")),
			patch.object(wa_tool, "_graph_root", return_value="http://graph.test/v1"),
			patch.object(wa_tool, "_free_form_refusal", return_value=None),
			patch.object(wa_tool, "_pre_send_refusal", return_value=None),
			patch("huf.ai.whatsapp.send_scope.check_caps", return_value=None),
		)

	def test_text_send_from_a_flow_step_has_the_node_id(self):
		from contextlib import ExitStack

		with ExitStack() as stack:
			for p in self._patched():
				stack.enter_context(p)
			post = stack.enter_context(patch.object(wa_tool.requests, "post", return_value=self._post()))
			stack.enter_context(tool_run_context(RunContext(extra={"flow_run": "R1", "flow_node_id": "menu_send"})))
			out = json.loads(wa_tool._capped_dispatch("send_message", {"to": "15550001111", "message": "hi", "gateway_name": "g"}, "g", None))
		self.assertTrue(out.get("success"), out)
		self.assertEqual(post.call_args.kwargs["json"]["biz_opaque_callback_data"], "menu_send")

	def test_an_agent_send_has_none(self):
		from contextlib import ExitStack

		with ExitStack() as stack:
			for p in self._patched():
				stack.enter_context(p)
			post = stack.enter_context(patch.object(wa_tool.requests, "post", return_value=self._post()))
			wa_tool._capped_dispatch("send_message", {"to": "15550001111", "message": "hi", "gateway_name": "g"}, "g", None)
		self.assertNotIn("biz_opaque_callback_data", post.call_args.kwargs["json"])
