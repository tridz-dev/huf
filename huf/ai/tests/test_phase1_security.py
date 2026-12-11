# Copyright (c) 2026, Tridz Technologies Pvt Ltd and Contributors
# See license.txt

"""
Phase 1 security & transaction safety tests.

Covers:
- transaction_checkpoint context awareness
- audio_service / orchestrator commit gating
- set_user restore guards
- capability checks on prompt_api and huf_data_table/api.py
- webhook endpoint signature/token validation
"""

import inspect
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase


class TestTransactionCheckpoint(IntegrationTestCase):
    """transaction_checkpoint must delegate to commit_if_background."""

    def test_checkpoint_calls_commit_if_background(self):
        from huf.ai.transaction import transaction_checkpoint

        with patch("huf.ai.transaction.commit_if_background") as mock_commit:
            transaction_checkpoint(reason="test_context")
            mock_commit.assert_called_once()


class TestCommitIfBackground(IntegrationTestCase):
    """commit_if_background must only commit outside HTTP requests."""

    def test_no_commit_inside_request(self):
        from huf.ai.transaction import commit_if_background

        # Never delattr frappe.local.request: once deleted, later assignments no longer
        # reach the frappe.request proxy and every following webhook test sees no request.
        previous = getattr(frappe.local, "request", None)
        frappe.local.request = frappe._dict(method="GET")
        try:
            with patch("huf.ai.transaction.safe_commit") as mock_commit:
                commit_if_background()
                mock_commit.assert_not_called()
        finally:
            frappe.local.request = previous

    def test_commit_outside_request(self):
        from huf.ai.transaction import commit_if_background

        previous = getattr(frappe.local, "request", None)
        frappe.local.request = None
        try:
            with patch("huf.ai.transaction.safe_commit") as mock_commit:
                commit_if_background()
                mock_commit.assert_called_once()
        finally:
            frappe.local.request = previous


class TestAudioServiceCommitGating(IntegrationTestCase):
    """create_audio_user_message must not hard-commit in request handlers."""

    def test_create_audio_user_message_uses_commit_if_background(self):
        from huf.ai import audio_service

        _previous_request = getattr(frappe.local, "request", None)

        frappe.local.request = frappe._dict(method="POST")
        try:
            file_doc = MagicMock(file_url="/files/audio.mp3")
            agent_doc = MagicMock(provider="openai", model="whisper-1")
            msg_doc = MagicMock()
            msg_doc.name = "MSG-0001"

            def get_doc(doctype, name=None, *args, **kwargs):
                if doctype == "File":
                    return file_doc
                if doctype == "Agent":
                    return agent_doc
                if doctype == "Agent Message":
                    return msg_doc
                if isinstance(doctype, dict) and doctype.get("doctype") == "Agent Message":
                    return msg_doc
                raise frappe.DoesNotExistError(f"{doctype} {name}")

            with patch("huf.ai.audio_service.commit_if_background") as mock_commit:
                with patch("frappe.get_doc", side_effect=get_doc):
                    with patch("frappe.db.get_value", return_value="test-agent"):
                        with patch("frappe.db.sql", return_value=[frappe._dict(last_index=0)]):
                            with patch("frappe.db.set_value"):
                                with patch("frappe.publish_realtime"):
                                    audio_service.create_audio_user_message(
                                    conversation_id="conv-1",
                                    file_id="file-1",
                                    transcript="hello",
                                    metadata={},
                                )
                mock_commit.assert_called_once()
        finally:
            frappe.local.request = _previous_request


class TestOrchestratorCommitGating(IntegrationTestCase):
    """create_orchestration must not hard-commit in request handlers."""

    def _make_agent_doc(self):
        return SimpleNamespace(
            name="test-agent",
            provider="openai",
            model="gpt-4o",
            default_plan=[],
        )

    def test_create_orchestration_uses_commit_if_background(self):
        from huf.ai.orchestration.orchestrator import create_orchestration

        agent_doc = self._make_agent_doc()
        orch = MagicMock()
        orch.agent_orchestration_plan = []
        orch.name = "ORCH-0001"

        _previous_request = getattr(frappe.local, "request", None)

        frappe.local.request = frappe._dict(method="POST")
        try:
            with patch("frappe.get_doc", return_value=agent_doc):
                with patch("frappe.new_doc", return_value=orch):
                    with patch("huf.ai.orchestration.orchestrator.commit_if_background") as mock_commit:
                        with patch("huf.ai.orchestration.orchestrator.run_planning", return_value=""):
                            create_orchestration("test-agent", "hello")
                        mock_commit.assert_called_once()
        finally:
            frappe.local.request = _previous_request


class TestSetUserRestoreGuards(IntegrationTestCase):
    """Temporary user switches must restore the original user."""

    def _tracking_set_user(self, user):
        """Mock set_user that also updates the in-memory session user."""
        frappe.session.user = user

    def test_agent_hooks_restores_user(self):
        from huf.ai.agent.hooks import run_agent_for_doc

        original_user = "test@example.com"
        target_user = "trigger@example.com"

        frappe.session.user = original_user
        try:
            with patch("frappe.set_user", side_effect=self._tracking_set_user) as mock_set_user:
                # The initiating user must exist for identity resolution to switch to it.
                with patch("frappe.db.exists", return_value=True), patch("huf.ai.agent.integration.run_agent_sync"):
                    run_agent_for_doc(
                        doc={"doctype": "Note", "name": "TEST-001"},
                        agent_name="test-agent",
                        instructions="test",
                        event_name="after_insert",
                        provider="openai",
                        model="gpt-4o",
                        initiating_user=target_user,
                    )

            calls = mock_set_user.call_args_list
            self.assertTrue(any(c.args == (target_user,) for c in calls))
            self.assertTrue(any(c.args == (original_user,) for c in calls))
        finally:
            frappe.session.user = "Administrator"

    def test_telegram_webhook_restores_user(self):
        from huf.ai.tools.telegram_webhook import process_telegram_update

        original_user = "test@example.com"

        frappe.session.user = original_user
        try:
            with patch("frappe.set_user", side_effect=self._tracking_set_user) as mock_set_user:
                with patch("frappe.db.exists", return_value=False):
                    process_telegram_update("bot-settings", {})

            calls = mock_set_user.call_args_list
            self.assertTrue(any(c.args == ("Administrator",) for c in calls))
            self.assertTrue(any(c.args == (original_user,) for c in calls))
        finally:
            frappe.session.user = "Administrator"


class TestPromptApiCapabilityChecks(IntegrationTestCase):
    """prompt_api endpoints require capabilities after removing ignore_permissions."""

    def test_create_new_version_requires_agent_create(self):
        from huf.ai import prompt_api

        with patch.object(prompt_api, "has_capability", return_value=False):
            with self.assertRaises(frappe.PermissionError):
                prompt_api.create_new_version("PROMPT-001", "body")

    def test_detach_from_template_requires_agent_edit(self):
        from huf.ai import prompt_api

        with patch.object(prompt_api, "has_capability", return_value=False):
            with self.assertRaises(frappe.PermissionError):
                prompt_api.detach_from_template("AGENT-001")

    def test_get_version_history_requires_agent_use(self):
        from huf.ai import prompt_api

        with patch.object(prompt_api, "has_capability", return_value=False):
            with self.assertRaises(frappe.PermissionError):
                prompt_api.get_version_history("PROMPT-001")


class TestHufDataTableCapabilityChecks(IntegrationTestCase):
    """huf_data_table/api.py endpoints require capabilities after removing ignore_permissions."""

    def test_create_data_table_requires_flows_manage(self):
        from huf.huf.doctype.huf_data_table import api as data_table_api

        with patch.object(data_table_api, "has_capability", return_value=False):
            with self.assertRaises(frappe.PermissionError):
                data_table_api.create_data_table("TestTable", [])

    def test_get_table_schema_requires_flows_use(self):
        from huf.huf.doctype.huf_data_table import api as data_table_api

        with patch.object(data_table_api, "has_capability", return_value=False):
            with self.assertRaises(frappe.PermissionError):
                data_table_api.get_table_schema("TABLE-001")


class TestWebhookEndpointSecurity(IntegrationTestCase):
    """allow_guest webhook endpoints must reject unsigned/invalid requests."""

    def test_telegram_webhook_rejects_missing_secret(self):
        from huf.ai.tools.telegram_webhook import handle_update

        settings = SimpleNamespace(
            service="telegram",
            is_active=True,
            get_password=lambda field: "secret-token",
        )

        mock_request = frappe._dict(args={"doc": "BOT-001"}, headers={}, get_data=lambda **kw: b"{}")
        # patch.object restores the original frappe.request proxy; assigning None would leave every later
        # test (and the webhook tests) without a request binding.
        _request_patch = patch.object(frappe, "request", mock_request)
        _request_patch.start()
        self.addCleanup(_request_patch.stop)
        # @rate_limit needs a client identity; outside a real HTTP request there is none.
        had_ip = hasattr(frappe.local, "request_ip")
        original_ip = getattr(frappe.local, "request_ip", None)
        frappe.local.request_ip = "127.0.0.1"
        try:
            with patch("frappe.db.exists", return_value=True):
                with patch("frappe.get_doc", return_value=settings):
                    result = handle_update()

            self.assertFalse(result.get("success"))
            self.assertIn("secret", result.get("error", "").lower())
        finally:
            pass
            if had_ip:
                frappe.local.request_ip = original_ip
            else:
                frappe.local.request_ip = None

    @unittest.skip("quarantined pending RegressionCI triage - see Tracks/RegressionCI/CONTEXT.md Quarantine backlog")
    def test_elevenlabs_webhook_rejects_invalid_signature(self):
        from huf.ai.providers.elevenlabs_convai_api import handle_elevenlabs_webhook

        settings = SimpleNamespace(
            provider="openai",
            agent_id="agent-123",
            get_password=lambda field: "webhook-secret",
        )

        mock_request = frappe._dict(
            get_data=lambda **kw: b'{"type":"post_call_transcription"}',
            headers={"elevenlabs-signature": "invalid"},
        )
        # patch.object restores the original frappe.request proxy; assigning None would leave every later
        # test (and the webhook tests) without a request binding.
        _request_patch = patch.object(frappe, "request", mock_request)
        _request_patch.start()
        self.addCleanup(_request_patch.stop)
        try:
            with patch("frappe.get_single", return_value=settings):
                result = handle_elevenlabs_webhook()

            self.assertEqual(result.get("status"), "forbidden")
        finally:
            pass

    def test_flow_webhook_rejects_invalid_key(self):
        from huf.ai.flow.api import flow_webhook

        defn_doc = SimpleNamespace(
            status="Active",
            definition_json='{"entry":"start","nodes":[{"id":"start","type":"trigger.webhook","config":{"method":"POST","secret":"correct-key-0123456789abcdefghijklmn"}}]}',
        )

        mock_request = frappe._dict(
            args={"secret": "correct-key-0123456789abcdefghijklmn"},
            headers={"X-Huf-Secret": "wrong-key"},
            get_data=lambda **kw: b"{}",
        )
        # patch.object restores the original frappe.request proxy; assigning None would leave every later
        # test (and the webhook tests) without a request binding.
        _request_patch = patch.object(frappe, "request", mock_request)
        _request_patch.start()
        self.addCleanup(_request_patch.stop)
        try:
            with patch("frappe.db.exists", return_value=True):
                with patch(
                    "frappe.db.get_value", return_value=("Active", "owner", defn_doc.definition_json)
                ):
                    with self.assertRaises(frappe.AuthenticationError):
                        inspect.unwrap(flow_webhook)("flow-1")
        finally:
            pass

    @unittest.skip("quarantined pending RegressionCI triage - see Tracks/RegressionCI/CONTEXT.md Quarantine backlog")
    def test_clean_flow_webhook_accepts_frappe_cloud_secret_header(self):
        from huf.ai.flow.api import flow_webhook_clean

        definition_json = (
            '{"entry":"start","nodes":[{"id":"start","type":"trigger.webhook",'
            '"config":{"secret":"correct-key-0123"}}]}'
        )
        defn_doc = SimpleNamespace(status="Active", definition_json=definition_json, owner="flow-owner")
        flow_run = SimpleNamespace(name="FLOW-RUN-1", status="Queued")
        mock_request = frappe._dict(
            args={},
            form={},
            headers={"X-Webhook-Secret": "correct-key"},
            get_data=lambda **kw: b'{"event":"Site Status Update","site":"demo.frappe.cloud"}',
        )
        # patch.object restores the original frappe.request proxy; assigning None would leave every later
        # test (and the webhook tests) without a request binding.
        _request_patch = patch.object(frappe, "request", mock_request)
        _request_patch.start()
        self.addCleanup(_request_patch.stop)
        try:
            with patch("frappe.get_all", return_value=[{"name": "flow-1", "definition_json": definition_json}]):
                with patch("frappe.db.exists", return_value=True):
                    with patch("frappe.get_doc", return_value=defn_doc):
                        with patch("frappe.set_user") as mock_set_user:
                            with patch("huf.ai.flow.engine.create_flow_run", return_value=flow_run) as mock_create_run:
                                with patch("frappe.enqueue") as mock_enqueue:
                                    result = flow_webhook_clean()

            self.assertEqual(result["flow_run_id"], "FLOW-RUN-1")
            mock_set_user.assert_called_once_with("flow-owner")
            mock_create_run.assert_called_once()
            self.assertEqual(mock_create_run.call_args.kwargs["flow_id"], "flow-1")
            self.assertEqual(mock_create_run.call_args.kwargs["payload"]["event"], "Site Status Update")
            mock_enqueue.assert_called_once()
        finally:
            pass

    def test_clean_flow_webhook_requires_flow_id_and_never_resolves_by_secret(self):
        from huf.ai.flow.api import flow_webhook_clean

        mock_request = frappe._dict(
            args={},
            form={},
            headers={"X-Huf-Secret": "shared-key"},
            get_data=lambda **kw: b"{}",
        )
        # patch.object restores the original frappe.request proxy; assigning None would leave every later
        # test (and the webhook tests) without a request binding.
        _request_patch = patch.object(frappe, "request", mock_request)
        _request_patch.start()
        self.addCleanup(_request_patch.stop)
        with patch("frappe.get_all") as get_all:
            with self.assertRaises(frappe.AuthenticationError):
                inspect.unwrap(flow_webhook_clean)()
            # no flow is looked up by its secret
            get_all.assert_not_called()

    def test_flow_webhook_ignores_query_secret(self):
        """A secret in the URL is not accepted, even when it is the right one."""
        from huf.ai.flow.api import flow_webhook

        secret = "correct-key-0123456789abcdefghijklmnop"
        defn_doc = SimpleNamespace(
            status="Active",
            definition_json='{"entry":"start","nodes":[{"id":"start","type":"trigger.webhook","config":{"method":"POST","secret":"%s"}}]}' % secret,
        )
        mock_request = frappe._dict(args={"secret": secret}, headers={}, get_data=lambda **kw: b"{}")
        _request_patch = patch.object(frappe, "request", mock_request)
        _request_patch.start()
        self.addCleanup(_request_patch.stop)
        with patch("frappe.db.exists", return_value=True):
            with patch("frappe.db.get_value", return_value=("Active", "owner", defn_doc.definition_json)):
                with self.assertRaises(frappe.AuthenticationError):
                    inspect.unwrap(flow_webhook)("flow-1")


class TestAddMessageApiPermissions(IntegrationTestCase):
    """MA-12: public add_message API must enforce conversation ownership and role allow-list."""

    def setUp(self):
        super().setUp()
        self._cleanup = []
        self._original_user = frappe.session.user

        # Ensure a test AI Provider / Model / Agent exist.
        provider_name = self._get_or_create_provider()
        model_name = self._get_or_create_model(provider_name)
        self.agent = self._create_agent(provider_name, model_name)

    def tearDown(self):
        for doctype, name in reversed(self._cleanup):
            try:
                frappe.delete_doc(doctype, name, ignore_permissions=True, force=True)
            except Exception:
                pass
        frappe.session.user = self._original_user
        super().tearDown()

    def _get_or_create_provider(self):
        existing = frappe.db.get_value("AI Provider", {"provider_name": "openai"}, "name")
        if existing:
            return existing
        provider = frappe.get_doc({
            "doctype": "AI Provider",
            "provider_name": "openai",
            "provider_type": "OpenAI Compatible",
        })
        provider.insert(ignore_permissions=True)
        self._cleanup.append(("AI Provider", provider.name))
        return provider.name

    def _get_or_create_model(self, provider):
        model_filters = {"provider": provider, "modalities": ["!=", "Decision"]}
        existing = frappe.db.get_value("AI Model", model_filters, "name")
        if existing:
            return existing
        model = frappe.get_doc({
            "doctype": "AI Model",
            "model_name": "gpt-4o-mini",
            "provider": provider,
        })
        model.insert(ignore_permissions=True)
        self._cleanup.append(("AI Model", model.name))
        return model.name

    def _create_agent(self, provider, model):
        agent = frappe.get_doc({
            "doctype": "Agent",
            "agent_name": f"test-agent-{frappe.generate_hash(length=8)}",
            "provider": provider,
            "model": model,
            "instructions": "You are a test agent for automated security tests.",
            "allow_all_users": 1,
        })
        agent.insert(ignore_permissions=True)
        self._cleanup.append(("Agent", agent.name))
        return agent

    def _create_user(self, roles=("Huf User",)):
        email = f"huf-test-{frappe.generate_hash(length=10)}@example.com"
        user = frappe.get_doc({
            "doctype": "User",
            "email": email,
            "first_name": "Test",
            "send_welcome_email": 0,
        })
        for role in roles:
            user.append("roles", {"role": role})
        user.insert(ignore_permissions=True)
        self._cleanup.append(("User", user.name))
        return user.name

    def _create_conversation(self, owner):
        # Create as owner so Frappe stamps the correct owner.
        frappe.session.user = owner
        conversation = frappe.get_doc({
            "doctype": "Agent Conversation",
            "agent": self.agent.name,
            "title": f"test-conv-{frappe.generate_hash(length=6)}",
            "session_id": f"test-session-{frappe.generate_hash(length=10)}",
            "is_active": 1,
        })
        conversation.insert(ignore_permissions=True)
        self._cleanup.append(("Agent Conversation", conversation.name))
        return conversation

    def test_user_cannot_add_message_to_other_users_conversation(self):
        from huf.ai.agent.chat import add_message

        user_a = self._create_user()
        user_b = self._create_user()

        conversation = self._create_conversation(user_a)
        frappe.session.user = user_b

        with self.assertRaises(frappe.PermissionError):
            add_message(
                conversation_id=conversation.name,
                role="user",
                content="injected message",
            )

    def test_add_message_rejects_agent_role_from_web_session(self):
        from huf.ai.agent.chat import add_message

        user = self._create_user()
        conversation = self._create_conversation(user)
        frappe.session.user = user

        with self.assertRaises(frappe.PermissionError):
            add_message(
                conversation_id=conversation.name,
                role="agent",
                content="injected agent message",
            )

    def test_owner_can_add_user_and_tool_messages(self):
        from huf.ai.agent.chat import add_message

        user = self._create_user()
        conversation = self._create_conversation(user)
        frappe.session.user = user

        result_user = add_message(
            conversation_id=conversation.name,
            role="user",
            content="hello",
        )
        self.assertTrue(result_user.get("success"))

        result_tool = add_message(
            conversation_id=conversation.name,
            role="tool",
            content="tool result",
            record_kind="tool_result",
        )
        self.assertTrue(result_tool.get("success"))
