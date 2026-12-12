"""T-302: B-10b (run_agent_sync / create_conversation allow_chat), B-15 (SSE model override), embed note.

Run: bench --site <site> run-tests --app huf --module huf.ai.agent.tests.test_t302_followups
"""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.agent import access, chat
from huf.ai.agent.stream_renderer import AgentStreamRenderer
from huf.ai.providers import litellm as llm

RUN_CMD = "huf.ai.agent.integration.run_agent_sync"


def _throw(msg, exc=frappe.ValidationError, *a, **k):
	raise exc(msg)


def _agent(allow_chat):
	d = {"allow_chat": allow_chat}
	return SimpleNamespace(name="Agent A", allow_chat=allow_chat, get=lambda k, default=None: d.get(k, default))


def _local(request=True, cmd=None, user="u@example.com"):
	return SimpleNamespace(
		local=SimpleNamespace(request=SimpleNamespace(path="/api/method/" + (cmd or "x")) if request else None),
		form_dict={"cmd": cmd} if cmd else {},
		session=SimpleNamespace(user=user),
		throw=_throw,
		ValidationError=frappe.ValidationError,
	)


class TestRunAgentSyncHttpGate(unittest.TestCase):
	def _gate(self, fake, agent):
		with patch.object(access, "frappe", fake), patch.object(access, "_", side_effect=lambda m: m):
			access.assert_http_run_allows_chat(agent)

	def test_direct_http_call_rejected_when_chat_disabled(self):
		with self.assertRaises(frappe.ValidationError):
			self._gate(_local(cmd=RUN_CMD), _agent(0))

	def test_direct_http_call_allowed_when_chat_enabled(self):
		self._gate(_local(cmd=RUN_CMD), _agent(1))

	def test_internal_python_call_without_request_stays_ungated(self):
		self._gate(_local(request=False), _agent(0))

	def test_internal_call_inside_other_endpoint_stays_ungated(self):
		self._gate(_local(cmd="huf.api.some_other_endpoint"), _agent(0))

	def test_administrator_stays_ungated(self):
		self._gate(_local(cmd=RUN_CMD, user="Administrator"), _agent(0))

	def test_path_fallback_when_form_dict_has_no_cmd(self):
		fake = _local(cmd=None)
		fake.local.request = SimpleNamespace(path="/api/method/" + RUN_CMD)
		with self.assertRaises(frappe.ValidationError):
			self._gate(fake, _agent(0))

	def test_v2_path_rejected_when_chat_disabled(self):
		for path in ("/api/v2/method/" + RUN_CMD, "/api/v2/method/" + RUN_CMD + "/"):
			fake = _local(cmd=None)
			fake.local.request = SimpleNamespace(path=path)
			with self.subTest(path=path), self.assertRaises(frappe.ValidationError):
				self._gate(fake, _agent(0))

	def test_v2_path_other_endpoint_stays_ungated(self):
		fake = _local(cmd=None)
		fake.local.request = SimpleNamespace(path="/api/v2/method/huf.api.other")
		self._gate(fake, _agent(0))


class TestCreateConversationAllowChat(unittest.TestCase):
	def test_rejected_when_chat_disabled(self):
		with patch.object(chat.frappe, "session", SimpleNamespace(user="u@example.com")), \
			patch.object(chat.frappe, "get_doc", return_value=_agent(0)), \
			patch.object(chat, "assert_agent_access"), \
			patch.object(access.frappe, "throw", side_effect=_throw), \
			patch.object(access, "_", side_effect=lambda m: m), \
			patch.object(chat, "ConversationManager") as cm:
			with self.assertRaises(frappe.ValidationError):
				chat.create_conversation(agent="Agent A")
			cm.assert_not_called()

	def test_allowed_when_chat_enabled(self):
		conv = SimpleNamespace(name="C1", db_set=MagicMock())
		with patch.object(chat.frappe, "session", SimpleNamespace(user="u@example.com")), \
			patch.object(chat.frappe, "get_doc", return_value=_agent(1)), \
			patch.object(chat, "assert_agent_access"), \
			patch.object(chat, "_host_for_new_conversation", return_value=None), \
			patch.object(chat, "ConversationManager") as cm:
			cm.return_value.create_new_conversation.return_value = conv
			self.assertEqual(chat.create_conversation(agent="Agent A")["conversation_id"], "C1")


class TestSseModelOverride(unittest.TestCase):
	def _render(self, params, allowed, conv_row=None, user="u@example.com"):
		renderer = AgentStreamRenderer.__new__(AgentStreamRenderer)
		renderer.path = "huf/stream/A"
		renderer.http_status_code = 200
		agent = MagicMock(model="M0", provider="P0", run_immediately=1)
		db = MagicMock()
		db.get_value.return_value = conv_row
		m = "huf.ai.agent.stream_renderer.frappe"
		with patch(m + ".form_dict", dict(params, prompt="hi")), \
			patch(m + ".request", new=MagicMock(method="GET")), \
			patch(m + ".get_doc", return_value=agent), \
			patch(m + ".has_permission", return_value=True), \
			patch(m + ".session", SimpleNamespace(user=user)), \
			patch(m + ".db", db), \
			patch("huf.ai.agent.stream_renderer._has_queued_runs", return_value=False), \
			patch("huf.ai.agent.chat_guards.model_override.is_model_override_allowed", return_value=allowed) as chk:
			resp = renderer._render_agent_stream("A")
		body = b"".join(c if isinstance(c, bytes) else c.encode() for c in resp.response)
		return resp, body, chk

	def test_rejects_override_without_capability(self):
		resp, body, _ = self._render({"model": "other"}, allowed=False)
		self.assertEqual(json.loads(body.decode()[len("data: "):].strip())["error"], "Model override not allowed for this agent")

	def test_allows_when_permitted(self):
		resp, body, chk = self._render({"model": "other"}, allowed=True)
		chk.assert_called_once()
		self.assertNotIn(b"Model override not allowed", body)

	def test_conversation_inherited_model_is_not_an_override(self):
		resp, body, _ = self._render(
			{"model": "stored", "conversation_id": "C1"}, allowed=False,
			conv_row={"model": "stored", "owner": "u@example.com"},
		)
		self.assertNotIn(b"Model override not allowed", body)

	def test_inherited_model_of_someone_elses_conversation_is_rejected(self):
		resp, body, _ = self._render(
			{"model": "stored", "conversation_id": "C1"}, allowed=False,
			conv_row={"model": "stored", "owner": "other@example.com"},
		)
		self.assertIn(b"Model override not allowed", body)

	def test_no_model_is_not_checked_as_override(self):
		resp, body, chk = self._render({}, allowed=True)
		self.assertNotIn(b"Model override not allowed", body)


class TestImageEmbedPermissionNote(unittest.TestCase):
	def test_permission_error_yields_visible_note(self):
		with patch("huf.ai.ocr_engine._resolve_file_doc", side_effect=frappe.PermissionError("no")):
			part = llm._file_dict_to_data_image_url({"is_image": 1, "file_id": "F1"})
		self.assertEqual(part["type"], "text")
		self.assertIn("not have access", part["text"])

	def test_note_reaches_user_content(self):
		with patch("huf.ai.ocr_engine._resolve_file_doc", side_effect=frappe.PermissionError("no")):
			out = llm._append_context_images_to_user_content("hello", [{"is_image": 1, "file_id": "F1"}])
		self.assertEqual(out[0], {"type": "text", "text": "hello"})
		self.assertIn("not have access", out[1]["text"])
