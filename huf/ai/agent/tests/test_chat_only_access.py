"""T-306: a chat-only user (chat.use, no agent.use, no flows.use) can open the chat mount and run chat agents.

Site-backed (needs a connected site with users e2e.chat@example.com (role Huf Chat Only) and
e2e.full@example.com and the seeded E2E agents; skipped otherwise). Everything rolls back.
Run in-process: cd <bench>/sites && ../env/bin/python -m unittest huf.ai.agent.tests.test_chat_only_access
(with PYTHONPATH = the worktree and frappe.init/connect done by the runner), or via bench run-tests.
"""
import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.agent import access, integration
from huf.permissions import CAPABILITIES, DEFAULT_ROLE_CAPABILITIES, has_capability
from huf.www import huf as page

CHAT_USER = "e2e.chat@example.com"
FULL_USER = "e2e.full@example.com"
PERMITTED = "E2E Streaming Agent"  # allow_chat=1, allow_all_users=1
RESTRICTED = "E2E Restricted Agent"  # allow_chat=1, not open to the chat user


def _site_ready():
	try:
		return bool(
			frappe.db
			and frappe.db.exists("User", CHAT_USER)
			and frappe.db.exists("Agent", PERMITTED)
			and frappe.db.exists("Agent", RESTRICTED)
		)
	except Exception:
		return False


class TestCapabilityCatalogue(unittest.TestCase):
	def test_model_override_is_grantable_but_not_default(self):
		self.assertIn("agent.model.override", CAPABILITIES)
		for role in ("Huf Manager", "Huf User", "Huf Viewer", "Huf Gateway User"):
			self.assertNotIn("agent.model.override", DEFAULT_ROLE_CAPABILITIES[role], role)
		self.assertIn("agent.model.override", DEFAULT_ROLE_CAPABILITIES["Huf Admin"])


class TestRunCapability(unittest.TestCase):
	"""has_agent_run_capability: agent.use, or chat.use on an allow_chat agent."""

	def _check(self, caps, allow_chat):
		agent = SimpleNamespace(name="A", allow_chat=allow_chat)
		with patch("huf.permissions.has_capability", side_effect=lambda u, c: c in caps):
			return access.has_agent_run_capability("u@example.com", agent)

	def test_agent_use_runs_any_agent(self):
		self.assertTrue(self._check({"agent.use"}, 0))

	def test_chat_use_runs_chat_enabled_agent(self):
		self.assertTrue(self._check({"chat.use", "chat.view_own"}, 1))

	def test_chat_use_cannot_run_agent_with_chat_disabled(self):
		self.assertFalse(self._check({"chat.use"}, 0))

	def test_viewer_without_chat_use_cannot_run_via_chat_path(self):
		# Huf Viewer holds agent.use (runs anything it can access) but not chat.use.
		self.assertFalse(self._check({"chat.view_own"}, 1))


@unittest.skipUnless(_site_ready(), "needs the chat-e2e seeded site")
class TestChatOnlyUserOnSite(unittest.TestCase):
	def setUp(self):
		self._user = frappe.session.user
		frappe.set_user(CHAT_USER)
		frappe.local.flags.redirect_location = None

	def tearDown(self):
		frappe.set_user(self._user)
		frappe.db.rollback()

	def _open(self, path):
		frappe.local.request = SimpleNamespace(path=path)
		page._check_huf_access()

	# --- the user as seeded -----------------------------------------------------------------

	def test_user_shape(self):
		self.assertTrue(has_capability(CHAT_USER, "chat.use"))
		self.assertFalse(has_capability(CHAT_USER, "agent.use"))
		self.assertFalse(has_capability(CHAT_USER, "flows.use"))

	# --- page guard -------------------------------------------------------------------------

	def test_chat_mount_loads(self):
		for path in ("/huf/ui/chat", "/huf/ui/chat/", "/HUF//ui/Chat/abc"):
			self._open(path)  # no exception

	def test_other_pages_redirect_to_the_chat_mount(self):
		for path in ("/huf", "/huf/flows", "/huf/agents", "/huf/chat/x", "/huf/ui/chatter"):
			frappe.local.flags.redirect_location = None
			with self.assertRaises(frappe.Redirect, msg=path):
				self._open(path)
			self.assertEqual(frappe.local.flags.redirect_location, "/huf/ui/chat", path)

	def test_flows_pages_are_not_served_to_the_chat_user(self):
		with patch.object(page, "build_boot_context") as boot, self.assertRaises(frappe.Redirect):
			frappe.local.request = SimpleNamespace(path="/huf/flows/f1")
			page.get_context(frappe._dict())
		boot.assert_not_called()

	def test_user_without_chat_use_still_gets_403(self):
		with patch("huf.permissions.has_capability", return_value=False), self.assertRaises(page.HufNotPermitted):
			self._open("/huf/ui/chat")

	def test_flows_api_still_refuses_the_chat_user(self):
		from huf.ai.flow.app_scope.api_guards import guard_huf_only

		with self.assertRaises(frappe.PermissionError):
			guard_huf_only()

	def test_full_user_is_unchanged(self):
		frappe.set_user(FULL_USER)
		self._open("/huf/flows")  # flows.use: no redirect, no 403

	# --- run path (REST identity gate) -------------------------------------------------------

	def _identity(self, agent):
		doc = frappe.get_doc("Agent", agent)
		return access.resolve_run_identity_and_authorize(doc, access.TRIGGER_DIRECT_API, {"user": CHAT_USER})

	def test_can_run_permitted_chat_agent(self):
		self.assertTrue(self._identity(PERMITTED).authorized)

	def test_cannot_run_agent_not_shared_with_them(self):
		result = self._identity(RESTRICTED)
		self.assertFalse(result.authorized)
		self.assertIn("access", result.reason)

	def test_chat_disabled_agent_is_not_run_by_capability_alone(self):
		doc = frappe.get_doc("Agent", PERMITTED)
		doc.allow_chat = 0
		self.assertFalse(access.has_agent_run_capability(CHAT_USER, doc))

	# --- run path (SSE) ---------------------------------------------------------------------

	def _first_error(self, agent):
		async def go():
			cm = MagicMock()
			cm.return_value.create_new_conversation.side_effect = RuntimeError("past-the-gates")
			cm.return_value.get_or_create_conversation.side_effect = RuntimeError("past-the-gates")
			with patch.object(integration, "ConversationManager", cm):
				gen = integration._run_agent_stream_impl(agent, "hi", channel_id="Chat", create_new=True)
				try:
					async for chunk in gen:
						return chunk, cm
				except RuntimeError as e:
					return {"type": "error", "error": str(e)}, cm
				finally:
					await gen.aclose()
			return None, cm

		return asyncio.run(go())

	def test_sse_permitted_agent_passes_the_gates(self):
		chunk, cm = self._first_error(PERMITTED)
		self.assertTrue(cm.called, chunk)  # reached conversation creation: access + capability + allow_chat passed

	def test_sse_non_permitted_agent_is_refused(self):
		chunk, cm = self._first_error(RESTRICTED)
		self.assertEqual(chunk["type"], "error")
		self.assertFalse(cm.called)
		self.assertIn("access", chunk["error"].lower())
