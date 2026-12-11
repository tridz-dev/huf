"""Focused unit tests for the provider-neutral Gateway foundation."""

import json
import sys
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime

from huf.ai import gateway_service
from huf.ai.gateway_adapters.types import GatewayReply, OutboundDelivery


def gateway(**overrides):
    values = {
        "name": "Support Telegram",
        "provider": "Telegram",
        "is_enabled": 1,
        "default_target_type": "",
        "default_agent": "",
        "default_flow": "",
        "direct_policy": "Allow list",
        "room_policy": "Allow list",
        "room_sender_policy": "Allow list",
        "mention_required": 1,
        "pairing_ttl_minutes": 60,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def binding(**overrides):
    values = {
        "name": "BIND-001",
        "priority": 100,
        "match_type": "Any conversation",
        "match_value": "",
        "target_type": "Agent",
        "agent": "Support Agent",
        "flow": "",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class TestGatewayRouting(unittest.TestCase):
    @patch("huf.ai.gateway_service.frappe")
    def test_highest_priority_matching_binding_wins(self, mock_frappe):
        mock_frappe.get_doc.return_value = gateway()
        mock_frappe.get_all.return_value = [
            binding(name="wrong-room", priority=1, match_type="Room or channel", match_value="sales"),
            binding(name="thread", priority=20, match_type="Thread", match_value="42", agent="Thread Agent"),
            binding(name="any", priority=100, agent="Fallback Agent"),
        ]

        route = gateway_service.resolve_gateway_route(
            "Support Telegram", {"conversation_id": "support", "thread_id": "42"}
        )

        assert route == {
            "status": "Queued",
            "binding": "thread",
            "target_type": "Agent",
            "agent": "Thread Agent",
            "flow": None,
        }

    @patch("huf.ai.gateway_service.frappe")
    def test_default_route_is_used_only_after_no_binding_matches(self, mock_frappe):
        mock_frappe.get_doc.return_value = gateway(default_target_type="Flow", default_flow="Escalate")
        mock_frappe.get_all.return_value = [
            binding(match_type="Sender", match_value="allowed-user", agent="Personal Agent")
        ]

        route = gateway_service.resolve_gateway_route("Support Telegram", {"sender_id": "other-user"})

        assert route == {
            "status": "Queued",
            "binding": None,
            "target_type": "Flow",
            "agent": None,
            "flow": "Escalate",
        }

    @patch("huf.ai.gateway_service.frappe")
    def test_disabled_gateway_never_routes(self, mock_frappe):
        mock_frappe.get_doc.return_value = gateway(is_enabled=0)

        route = gateway_service.resolve_gateway_route("Support Telegram", {"sender_id": "anyone"})

        assert route == {"status": "Rejected", "reason": "Gateway is disabled"}
        mock_frappe.get_all.assert_not_called()


class TestGatewayIngress(unittest.TestCase):
    def setUp(self):
        self.now_datetime = patch(
            "huf.ai.gateway_service.now_datetime", return_value=datetime(2026, 7, 26, 0, 0, 0)
        )
        self.now_datetime.start()

    def tearDown(self):
        self.now_datetime.stop()

    def test_payload_redaction_removes_provider_secrets(self):
        assert gateway_service._redact_payload(
            {"token": "top-secret", "body": {"signature": "sig", "message": "hello"}}
        ) == {"token": "[redacted]", "body": {"signature": "[redacted]", "message": "hello"}}

    def test_payload_redaction_stringifies_non_json_native_values(self):
        """GW-04: a real inbound Communication's `as_dict()` carries native
        `datetime`/`Decimal` values. Gateway Event's `raw_payload` is a JSON
        field with no `default=str`, so these must be coerced to strings
        rather than passed through and left to crash `json.dumps`."""
        from decimal import Decimal

        payload = {
            "communication_date": datetime(2026, 7, 26, 12, 0, 0),
            "amount": Decimal("9.99"),
            "tags": (datetime(2026, 1, 1), "kept"),
            "message": "kept",
        }
        redacted = gateway_service._redact_payload(payload)
        assert redacted["communication_date"] == str(datetime(2026, 7, 26, 12, 0, 0))
        assert redacted["amount"] == str(Decimal("9.99"))
        assert redacted["tags"] == [str(datetime(2026, 1, 1)), "kept"]
        assert redacted["message"] == "kept"
        # Must actually be JSON-serializable now.
        json.dumps(redacted)

    def test_payload_redaction_covers_additional_credential_keys(self):
        """ST-R5.13: SENSITIVE_PAYLOAD_KEYS was extended with additional
        credential-related field names cross-referenced against adapter
        credential_schema definitions (huf/ai/gateway_adapters/*.py)."""
        payload = {
            "bearer_token": "a",
            "x_api_key": "b",
            "auth_token": "c",
            "webhook_secret": "d",
            "access_token": "e",
            "client_secret": "f",
            "signing_secret": "g",
            "corp_secret": "h",
            "callback_token": "i",
            "app_secret": "j",
            "app_password": "k",
            "bot_token": "l",
            "public_key": "m",
            "community_token": "n",
            "callback_secret": "o",
            "verification_token": "p",
            "message": "kept",
        }
        redacted = gateway_service._redact_payload(payload)
        for key in payload:
            if key == "message":
                continue
            assert redacted[key] == "[redacted]", f"{key} was not redacted"
        assert redacted["message"] == "kept"

    @patch("huf.ai.gateway_service.frappe")
    def test_duplicate_provider_event_is_a_noop(self, mock_frappe):
        mock_frappe.db.get_value.return_value = "GATEWAY-EVENT-0001"

        result = gateway_service.ingest_gateway_event(
            "Support Telegram", "update:123", {"sender_id": "1"}, verified_sender=True
        )

        assert result == {"duplicate": True, "event_name": "GATEWAY-EVENT-0001"}
        mock_frappe.get_doc.assert_not_called()
        mock_frappe.enqueue.assert_not_called()

    @patch("huf.ai.gateway_service.frappe")
    def test_unverified_event_is_persisted_but_never_dispatched(self, mock_frappe):
        mock_frappe.db.get_value.return_value = None
        event = MagicMock()
        event.name = "GATEWAY-EVENT-0002"
        mock_frappe.get_doc.return_value = event

        result = gateway_service.ingest_gateway_event(
            "Support Telegram", "update:124", {"sender_id": "1"}, verified_sender=False
        )

        assert result == {"event_name": "GATEWAY-EVENT-0002", "status": "Rejected"}
        event.insert.assert_called_once_with(ignore_permissions=True)
        event.db_set.assert_called_once_with(
            {"status": "Rejected", "error_message": "Provider did not verify sender"}
        )
        mock_frappe.enqueue.assert_not_called()

    @patch("huf.ai.gateway_service.frappe")
    def test_verified_but_unapproved_sender_is_rejected(self, mock_frappe):
        mock_frappe.db.get_value.return_value = None
        event = MagicMock()
        event.name = "GATEWAY-EVENT-0003"

        def get_doc(value, *args, **kwargs):
            if value == "Gateway":
                return gateway(direct_policy="Disabled")
            return event

        mock_frappe.get_doc.side_effect = get_doc

        result = gateway_service.ingest_gateway_event(
            "Support Telegram", "update:125", {"sender_id": "1"}, verified_sender=True
        )

        assert result == {"event_name": "GATEWAY-EVENT-0003", "status": "Rejected"}
        event.db_set.assert_called_once_with(
            {"status": "Rejected", "error_message": "Sender is not approved for this gateway"}
        )
        mock_frappe.enqueue.assert_not_called()

    @patch("huf.ai.gateway_service.frappe")
    def test_direct_allow_list_requires_normalized_approved_entry(self, mock_frappe):
        mock_frappe.get_all.return_value = ["ACCESS-001"]
        admitted, _ = gateway_service._admission(gateway(), {"sender_id": "provider:42"})
        assert admitted is True
        assert mock_frappe.get_all.call_args.args[0] == "Gateway Access Entry"

    @patch("huf.ai.gateway_service.frappe")
    def test_expired_access_entry_does_not_admit_sender(self, mock_frappe):
        mock_frappe.get_all.return_value = []
        admitted, _ = gateway_service._admission(gateway(), {"sender_id": "provider:42"})
        assert admitted is False
        assert ["expires_at", ">=", gateway_service.now_datetime()] in mock_frappe.get_all.call_args.kwargs["or_filters"]

    @patch("huf.ai.gateway_service.frappe")
    def test_pairing_creates_pending_entry_and_never_admits_triggering_message(self, mock_frappe):
        mock_frappe.db.exists.return_value = None
        # _create_pairing_request checks for an existing pending entry via
        # frappe.get_all before creating one; a bare MagicMock return value
        # is truthy and would short-circuit into the "reuse existing" branch
        # instead of the "create new" branch this test exercises.
        mock_frappe.get_all.return_value = []
        admitted, reason = gateway_service._admission(gateway(direct_policy="Pairing"), {"sender_id": "42"})
        assert admitted is False
        # The reason now also carries the generated pairing code so the
        # sender-facing message can quote it; that value comes from a fully
        # mocked frappe here, so assert the stable prefix rather than an
        # exact match on the (mocked, nondeterministic) code suffix.
        assert reason.startswith("Sender pairing approval is required")
        pending = mock_frappe.get_doc.call_args.args[0]
        assert pending["doctype"] == "Gateway Access Entry"
        assert pending["state"] == "Pending"

    @patch("huf.ai.gateway_service.frappe")
    def test_pairing_uses_display_name_when_provided(self, mock_frappe):
        mock_frappe.get_all.return_value = []
        gateway_service._admission(
            gateway(direct_policy="Pairing"), {"sender_id": "42", "display_name": "@janedoe"}
        )
        pending = mock_frappe.get_doc.call_args.args[0]
        assert pending["display_label"] == "@janedoe"

    @patch("huf.ai.gateway_service.frappe")
    def test_pairing_falls_back_to_bare_sender_id_without_display_name(self, mock_frappe):
        mock_frappe.get_all.return_value = []
        gateway_service._admission(gateway(direct_policy="Pairing"), {"sender_id": "42"})
        pending = mock_frappe.get_doc.call_args.args[0]
        assert pending["display_label"] == "Sender 42"

    @patch("huf.ai.gateway_service.frappe")
    def test_room_requires_room_sender_and_mention_when_configured(self, mock_frappe):
        admitted, reason = gateway_service._admission(gateway(), {"sender_id": "42", "conversation_id": "room:1", "is_room": True, "mentioned": False})
        assert admitted is False
        assert reason == "Room messages must mention the gateway"

    @patch("huf.ai.gateway_service.frappe")
    def test_room_open_policy_admits_without_an_access_entry(self, mock_frappe):
        """Regression: `Open` used to AND against `== "Allow list"`, making it
        unconditionally False -- stricter than `Allow list`, the inverse of
        what the label promises."""
        admitted, _ = gateway_service._admission(
            gateway(room_policy="Open", room_sender_policy="Open", mention_required=0),
            {"sender_id": "42", "conversation_id": "room:1", "is_room": True, "mentioned": False},
        )
        assert admitted is True
        mock_frappe.get_all.assert_not_called()

    @patch("huf.ai.gateway_service.frappe")
    def test_room_allow_list_still_requires_an_approved_access_entry(self, mock_frappe):
        mock_frappe.get_all.return_value = []
        admitted, _ = gateway_service._admission(
            gateway(room_policy="Allow list", room_sender_policy="Open", mention_required=0),
            {"sender_id": "42", "conversation_id": "room:1", "is_room": True, "mentioned": False},
        )
        assert admitted is False

    @patch("huf.ai.gateway_service.frappe")
    def test_room_disabled_policy_never_admits(self, mock_frappe):
        admitted, _ = gateway_service._admission(
            gateway(room_policy="Disabled", room_sender_policy="Open", mention_required=0),
            {"sender_id": "42", "conversation_id": "room:1", "is_room": True, "mentioned": False},
        )
        assert admitted is False
        mock_frappe.get_all.assert_not_called()


def access_entry(**overrides):
    values = {
        "name": "ACCESS-001",
        "gateway": "Support Telegram",
        "provider": "Telegram",
        "external_id": "42",
        "state": "Pending",
        "expires_at": None,
    }
    values.update(overrides)
    entry = MagicMock(**values)
    entry.name = values["name"]
    entry.gateway = values["gateway"]
    entry.provider = values["provider"]
    entry.external_id = values["external_id"]
    entry.state = values["state"]
    entry.expires_at = values["expires_at"]
    entry.integration_settings = None
    return entry


class TestPurgeOldRejectedGatewayEvents(unittest.TestCase):
    """ST-R5.17: rejected Gateway Event rows are retained for forensic audit
    (the insert-before-admission ordering in ingest_gateway_event is
    deliberate and must not be removed), but bounded by a retention job that
    purges Rejected rows past a TTL."""

    @patch("huf.ai.gateway_service.frappe")
    def test_deletes_only_rejected_rows_older_than_default_ttl(self, mock_frappe):
        fixed_now = datetime(2026, 8, 1, 0, 0, 0)
        mock_frappe.utils.now_datetime = MagicMock(return_value=fixed_now)
        with patch("huf.ai.gateway_service.now_datetime", return_value=fixed_now):
            gateway_service.purge_old_rejected_gateway_events()

        expected_cutoff = add_to_date(fixed_now, days=-30)
        mock_frappe.db.delete.assert_called_once_with(
            "Gateway Event",
            {"status": "Rejected", "received_at": ["<", expected_cutoff]},
        )

    @patch("huf.ai.gateway_service.frappe")
    def test_custom_retention_window_is_honored(self, mock_frappe):
        fixed_now = datetime(2026, 8, 1, 0, 0, 0)
        with patch("huf.ai.gateway_service.now_datetime", return_value=fixed_now):
            gateway_service.purge_old_rejected_gateway_events(retention_days=7)

        expected_cutoff = add_to_date(fixed_now, days=-7)
        mock_frappe.db.delete.assert_called_once_with(
            "Gateway Event",
            {"status": "Rejected", "received_at": ["<", expected_cutoff]},
        )

    @patch("huf.ai.gateway_service.frappe")
    def test_only_rejected_status_is_targeted_never_other_statuses(self, mock_frappe):
        fixed_now = datetime(2026, 8, 1, 0, 0, 0)
        with patch("huf.ai.gateway_service.now_datetime", return_value=fixed_now):
            gateway_service.purge_old_rejected_gateway_events()

        filters = mock_frappe.db.delete.call_args.args[1]
        assert filters["status"] == "Rejected"

    @patch("huf.ai.gateway_service.frappe")
    def test_returns_delete_result(self, mock_frappe):
        mock_frappe.db.delete.return_value = 5
        with patch("huf.ai.gateway_service.now_datetime", return_value=datetime(2026, 8, 1)):
            result = gateway_service.purge_old_rejected_gateway_events()
        assert result == 5


class TestPairingReplyEnabled(unittest.TestCase):
    """`pairing_reply_enabled` (default on) gates the outbound "here's your
    code" reply without affecting whether the pending entry itself is
    created -- Email/SMS-style shared inboxes can opt out of the automated
    reply while still queueing the request for approval."""

    @staticmethod
    def _get_doc_side_effect(*args, **kwargs):
        """frappe.get_doc({...}) creates the pending entry (needs a working
        .insert()); frappe.get_doc("Integration Settings", name) fetches
        credentials -- distinguish them by the first positional arg's type."""
        if args and isinstance(args[0], dict):
            entry_doc = MagicMock()
            entry_doc.insert.return_value = entry_doc
            return entry_doc
        return SimpleNamespace(credentials=[])

    def setUp(self):
        self.now_datetime = patch(
            "huf.ai.gateway_service.now_datetime", return_value=datetime(2026, 7, 26, 0, 0, 0)
        )
        self.now_datetime.start()
        self.addCleanup(self.now_datetime.stop)

    @patch("huf.ai.gateway_adapters.telegram_pipeline.build_sender")
    @patch("huf.ai.gateway_webhook._adapter_class_for_provider")
    @patch("huf.ai.gateway_service.frappe")
    def test_reply_sent_when_enabled(self, mock_frappe, mock_adapter_cls, mock_build_sender):
        mock_frappe.get_all.return_value = []
        mock_frappe.get_doc.side_effect = self._get_doc_side_effect
        adapter = MagicMock()
        # Two-level wiring: _adapter_class_for_provider returns a class,
        # the code instantiates it, so the returned instance must be adapter.
        mock_adapter_cls.return_value.return_value = adapter

        gw = gateway(direct_policy="Pairing", integration_settings="INT-001", pairing_reply_enabled=1)
        code = gateway_service._create_pairing_request(gw, "42")

        mock_adapter_cls.assert_called_once_with("Telegram")
        # Telegram sends through the gateway's own sender (parse mode applied), not adapter.send_reply.
        mock_build_sender.assert_called_once_with(adapter, gw)
        adapter.send_reply.assert_not_called()
        mock_build_sender.return_value.send_text.assert_called_once()
        conversation_id, text = mock_build_sender.return_value.send_text.call_args[0]
        assert conversation_id == "42"
        assert code in text

    @patch("huf.ai.gateway_webhook._adapter_class_for_provider")
    @patch("huf.ai.gateway_service.frappe")
    def test_reply_skipped_when_disabled(self, mock_frappe, mock_adapter_cls):
        mock_frappe.get_all.return_value = []
        adapter = MagicMock()
        mock_adapter_cls.return_value = adapter

        gw = gateway(direct_policy="Pairing", integration_settings="INT-001", pairing_reply_enabled=0)
        code = gateway_service._create_pairing_request(gw, "42")

        adapter.send_reply.assert_not_called()
        mock_adapter_cls.assert_not_called()
        # The pending entry is still created either way -- only the reply is gated.
        assert code
        pending = mock_frappe.get_doc.call_args.args[0]
        assert pending["doctype"] == "Gateway Access Entry"

    @patch("huf.ai.gateway_webhook._adapter_class_for_provider")
    @patch("huf.ai.gateway_service.frappe")
    def test_reply_defaults_to_disabled_on_gateways_without_the_field(self, mock_frappe, mock_adapter_cls):
        """Replies to unknown numbers are opt-in: no field means no reply (the entry is still created)."""
        mock_frappe.get_all.return_value = []
        mock_frappe.get_doc.side_effect = self._get_doc_side_effect

        gw = gateway(direct_policy="Pairing", integration_settings="INT-001")
        assert not hasattr(gw, "pairing_reply_enabled")
        code = gateway_service._create_pairing_request(gw, "42")

        assert code
        mock_adapter_cls.assert_not_called()


class TestApproveGatewayPairing(unittest.TestCase):
    """`approve_gateway_pairing` is the canonical approval path consolidating
    the orphaned `gateway_pairing_tools.approve_pairing_code` and the
    Desk-only `approve_gateway_access_entry` (kept as a thin alias below)."""

    def _admin(self, value):
        patcher = patch("huf.ai.gateway_service._is_gateway_admin", return_value=value)
        patcher.start()
        self.addCleanup(patcher.stop)

    @patch("huf.ai.gateway_service.now_datetime", return_value=datetime(2026, 7, 26, 0, 0, 0))
    @patch("huf.ai.gateway_service.frappe")
    def test_approve_by_pairing_code_clears_expires_at(self, mock_frappe, mock_now):
        """Regression: approval used to leave the pairing-request TTL on
        `expires_at`, so `_has_access_entry`'s `expires_at >= now` filter made
        an approved entry silently stop matching once that TTL elapsed."""
        entry = access_entry(expires_at=None)
        # frappe.get_all returns frappe._dict rows, and _find_pending_entry_by_code
        # reads row.pairing_code by attribute -- a plain dict here would raise.
        mock_frappe.get_all.return_value = [frappe._dict({"name": entry.name, "pairing_code": "PAIR-7A9KXM4Q"})]
        mock_frappe.get_doc.return_value = entry
        mock_frappe.has_permission.return_value = True
        self._admin(True)
        mock_frappe.session.user = "admin@example.com"

        result = gateway_service.approve_gateway_pairing("pair-7a9kxm4q", gateway="GW")

        assert result["state"] == "Approved"
        assert result["name"] == entry.name
        entry.update.assert_called_once_with(
            {
                "state": "Approved",
                "approved_by": "admin@example.com",
                "approved_at": mock_now.return_value,
                "expires_at": None,
            }
        )
        entry.save.assert_called_once()

    @patch("huf.ai.gateway_service.frappe")
    def test_approve_falls_back_to_legacy_entry_name(self, mock_frappe):
        """Backward compatibility: existing entry_name-based callers (Desk,
        the old approve_gateway_access_entry) must keep working."""
        entry = access_entry(name="ACCESS-LEGACY")
        mock_frappe.get_all.return_value = []  # no pairing_code match
        mock_frappe.db.exists.return_value = True
        mock_frappe.get_doc.return_value = entry
        mock_frappe.has_permission.return_value = True
        self._admin(True)
        mock_frappe.session.user = "admin@example.com"

        result = gateway_service.approve_gateway_pairing("ACCESS-LEGACY")

        assert result["name"] == "ACCESS-LEGACY"
        mock_frappe.db.exists.assert_called_once_with("Gateway Access Entry", "ACCESS-LEGACY")

    @patch("huf.ai.gateway_service.frappe")
    def test_unknown_code_or_name_is_rejected(self, mock_frappe):
        mock_frappe.get_all.return_value = []
        mock_frappe.db.exists.return_value = False
        mock_frappe.has_permission.return_value = True
        self._admin(True)
        mock_frappe.ValidationError = ValueError
        mock_frappe.throw.side_effect = ValueError("No pending pairing request found")

        with self.assertRaises(ValueError):
            gateway_service.approve_gateway_pairing("PAIR-0000")

    @patch("huf.ai.gateway_service.frappe")
    def test_expired_entry_is_rejected(self, mock_frappe):
        entry = access_entry(expires_at=datetime(2020, 1, 1))
        # frappe.get_all returns frappe._dict rows, and _find_pending_entry_by_code
        # reads row.pairing_code by attribute -- a plain dict here would raise.
        mock_frappe.get_all.return_value = [frappe._dict({"name": entry.name, "pairing_code": "PAIR-7A9KXM4Q"})]
        mock_frappe.get_doc.return_value = entry
        mock_frappe.has_permission.return_value = True
        self._admin(True)
        mock_frappe.ValidationError = ValueError
        mock_frappe.throw.side_effect = ValueError("This pairing request is not active.")

        with self.assertRaises(ValueError):
            gateway_service.approve_gateway_pairing("PAIR-7A9KXM4Q", gateway="GW")
        entry.save.assert_not_called()

    @patch("huf.ai.gateway_service.frappe")
    def test_already_approved_entry_is_rejected(self, mock_frappe):
        entry = access_entry(state="Approved")
        # frappe.get_all returns frappe._dict rows, and _find_pending_entry_by_code
        # reads row.pairing_code by attribute -- a plain dict here would raise.
        mock_frappe.get_all.return_value = [frappe._dict({"name": entry.name, "pairing_code": "PAIR-7A9KXM4Q"})]
        mock_frappe.get_doc.return_value = entry
        mock_frappe.has_permission.return_value = True
        self._admin(True)
        mock_frappe.ValidationError = ValueError
        mock_frappe.throw.side_effect = ValueError("This pairing request is not active.")

        with self.assertRaises(ValueError):
            gateway_service.approve_gateway_pairing("PAIR-7A9KXM4Q", gateway="GW")
        entry.save.assert_not_called()

    @patch("huf.ai.gateway_service.frappe")
    def test_approval_denied_without_write_permission(self, mock_frappe):
        mock_frappe.has_permission.return_value = True  # doctype write alone is not enough
        self._admin(False)
        mock_frappe.PermissionError = PermissionError
        mock_frappe.throw.side_effect = PermissionError("Not permitted")

        with self.assertRaises(PermissionError):
            gateway_service.approve_gateway_pairing("PAIR-7A9KXM4Q", gateway="GW")


class TestApproveGatewayAccessEntryAlias(unittest.TestCase):
    """approve_gateway_access_entry stays for backward compatibility, thinly
    wrapping approve_gateway_pairing."""

    @patch("huf.ai.gateway_service.now_datetime", return_value=datetime(2026, 7, 26, 0, 0, 0))
    @patch("huf.ai.gateway_service.frappe")
    def test_alias_delegates_to_approve_gateway_pairing(self, mock_frappe, mock_now):
        entry = access_entry(name="ACCESS-001")
        mock_frappe.get_all.return_value = []
        mock_frappe.db.exists.return_value = True
        mock_frappe.get_doc.return_value = entry
        mock_frappe.has_permission.return_value = True
        patch('huf.ai.gateway_service._is_gateway_admin', return_value=True).start()
        self.addCleanup(patch.stopall)
        mock_frappe.session.user = "admin@example.com"

        result = gateway_service.approve_gateway_access_entry("ACCESS-001")

        assert result == {"name": "ACCESS-001", "state": "Approved"}
        entry.update.assert_called_once_with(
            {
                "state": "Approved",
                "approved_by": "admin@example.com",
                "approved_at": mock_now.return_value,
                "expires_at": None,
            }
        )
        entry.save.assert_called_once()


class TestListGatewayAccessEntries(unittest.TestCase):
    def setUp(self):
        self._admin = patch("huf.ai.gateway_service._is_gateway_admin", return_value=True)
        self._admin.start()
        self.addCleanup(self._admin.stop)

    @patch("huf.ai.gateway_service.frappe")
    def test_defaults_to_pending_state(self, mock_frappe):
        mock_frappe.has_permission.return_value = True
        mock_frappe.get_all.return_value = []

        gateway_service.list_gateway_access_entries()

        assert mock_frappe.get_all.call_args.kwargs["filters"] == {"state": "Pending"}

    @patch("huf.ai.gateway_service.frappe")
    def test_filters_by_gateway_when_given(self, mock_frappe):
        mock_frappe.has_permission.return_value = True
        mock_frappe.get_all.return_value = []

        gateway_service.list_gateway_access_entries(gateway="Support Telegram", state="Approved")

        assert mock_frappe.get_all.call_args.kwargs["filters"] == {
            "state": "Approved",
            "gateway": "Support Telegram",
        }

    @patch("huf.ai.gateway_service.frappe")
    def test_denied_without_read_permission(self, mock_frappe):
        self._admin.stop()
        self.addCleanup(self._admin.start)
        patch("huf.ai.gateway_service._is_gateway_admin", return_value=False).start()
        self.addCleanup(patch.stopall)
        mock_frappe.PermissionError = PermissionError
        mock_frappe.throw.side_effect = PermissionError("Not permitted")

        with self.assertRaises(PermissionError):
            gateway_service.list_gateway_access_entries()


class TestRevokeGatewayAccessEntry(unittest.TestCase):
    def setUp(self):
        self._admin = patch("huf.ai.gateway_service._is_gateway_admin", return_value=True)
        self._admin.start()
        self.addCleanup(self._admin.stop)

    @patch("huf.ai.gateway_service.now_datetime", return_value=datetime(2026, 7, 26, 0, 0, 0))
    @patch("huf.ai.gateway_service.frappe")
    def test_revoke_sets_state_and_timestamp(self, mock_frappe, mock_now):
        entry = access_entry(state="Approved")
        mock_frappe.get_doc.return_value = entry
        mock_frappe.has_permission.return_value = True

        result = gateway_service.revoke_gateway_access_entry(entry.name)

        assert result == {"name": entry.name, "state": entry.state}
        entry.save.assert_called_once()
        updates = entry.update.call_args.args[0]
        assert updates["state"] == "Revoked" and updates["revoked_at"] == mock_now.return_value

    @patch("huf.ai.gateway_service.frappe")
    def test_revoke_denied_without_write_permission(self, mock_frappe):
        self._admin.stop()
        patch("huf.ai.gateway_service._is_gateway_admin", return_value=False).start()
        self.addCleanup(patch.stopall)
        mock_frappe.PermissionError = PermissionError
        mock_frappe.throw.side_effect = PermissionError("Not permitted")

        with self.assertRaises(PermissionError):
            gateway_service.revoke_gateway_access_entry("ACCESS-001")


class TestGatewayReplyDelivery(unittest.TestCase):
    @patch("huf.ai.gateway_service.frappe")
    @patch("huf.ai.gateway_webhook.send_gateway_reply")
    def test_agent_result_is_delivered_through_the_gateway(self, mock_send, mock_frappe):
        event = MagicMock(
            name="GATEWAY-EVENT-0004",
            status="Queued",
            gateway="Support VK",
            target_type="Agent",
            target_agent="Support Agent",
            message_text="hello",
            thread_id="123",
            conversation_id="2000000001",
            sender_id="42",
        )
        configured_gateway = gateway(name="Support VK", provider="VK", execution_user="gateway-bot")
        # Third item: the target Agent lookup for the pre-gate. Since GW-08 that
        # gate authorizes as the Gateway's execution_user, not as Guest, so this
        # Agent no longer needs allow_guest=1 to be reachable from a Gateway.
        target_agent_doc = MagicMock(allow_guest=False)
        mock_frappe.get_doc.side_effect = [event, configured_gateway, target_agent_doc]
        mock_run = MagicMock(return_value={"agent_run_id": "AR-001", "response": "Hello back"})
        mock_send.return_value = SimpleNamespace(provider_message_id="vk-message-1")

        with patch.dict(sys.modules, {"huf.ai.agent.integration": SimpleNamespace(run_agent_sync=mock_run)}), patch(
            "huf.ai.agent.access.check_agent_access", return_value=True
        ) as mock_check:
            result = gateway_service.process_gateway_event(event.name)

        # The pre-gate asked about execution_user, never about Guest.
        assert mock_check.call_args.args[1] == "gateway-bot"

        assert result == {
            "event_name": event.name,
            "status": "Succeeded",
            "agent_run_id": "AR-001",
            "provider_message_id": "vk-message-1",
        }
        assert mock_run.call_args.kwargs["now"] is True
        mock_send.assert_called_once_with(configured_gateway, event, "Hello back")


class TestRedactErrorText(unittest.TestCase):
    """GW-07: any outbound-provider-call exception whose string form embeds a
    URL credential (Telegram's `.../bot<TOKEN>/...` scheme, a Bearer header
    dump, or a token/secret query parameter) must not surface that credential
    in cleartext once it reaches an externally-readable field."""

    def test_redacts_telegram_style_bot_token_in_url(self):
        text = (
            "404 Client Error: Not Found for url: "
            "https://api.telegram.org/bot123456789:AAFakeTokenValue-1234567890/sendMessage"
        )
        redacted = gateway_service._redact_error_text(text)
        assert "AAFakeTokenValue" not in redacted
        assert "/bot[redacted]" in redacted

    def test_redacts_bearer_token_in_text(self):
        text = "Authorization failed: Bearer sk-live-abcdef1234567890 was rejected"
        redacted = gateway_service._redact_error_text(text)
        assert "sk-live-abcdef1234567890" not in redacted

    def test_redacts_token_query_parameter(self):
        text = "GET https://example.com/webhook?token=super-secret-value&ok=1 failed"
        redacted = gateway_service._redact_error_text(text)
        assert "super-secret-value" not in redacted

    def test_leaves_non_sensitive_text_untouched(self):
        text = "Gateway agent run completed without a text response."
        assert gateway_service._redact_error_text(text) == text

    def test_empty_text_is_a_noop(self):
        assert gateway_service._redact_error_text("") == ""


class TestThrottleOutboundSend(unittest.TestCase):
    """CL-02: every adapter declares GatewayCapabilities.max_outbound_messages_per_second;
    a burst of sends against one gateway must be spaced out to respect it."""

    def setUp(self):
        gateway_service._OUTBOUND_RATE_NEXT_ALLOWED.clear()

    def test_no_cap_never_sleeps(self):
        with patch.object(gateway_service, "_sleep") as mock_sleep:
            gateway_service._throttle_outbound_send("gw-1", None)
            gateway_service._throttle_outbound_send("gw-1", 0)
        mock_sleep.assert_not_called()

    def test_burst_is_throttled_to_the_declared_rate(self):
        """A mocked clock that never advances on its own means every wait the
        limiter computes must be satisfied by the `_sleep` calls it makes --
        assert those add up to the minimum spacing for the declared cap."""
        fake_now = [0.0]

        def fake_monotonic():
            return fake_now[0]

        def fake_sleep(seconds):
            fake_now[0] += seconds

        cap = 0.5  # WeCom-style low cap: one message every 2 seconds.
        with patch.object(gateway_service, "_monotonic", fake_monotonic), patch.object(
            gateway_service, "_sleep", fake_sleep
        ):
            for _ in range(4):
                gateway_service._throttle_outbound_send("wecom-gateway", cap)

        # 4 sends at 0.5/s must span at least 3 full intervals (6 seconds).
        assert fake_now[0] >= 3 * (1.0 / cap)

    def test_different_gateways_are_throttled_independently(self):
        with patch.object(gateway_service, "_monotonic", return_value=100.0), patch.object(
            gateway_service, "_sleep"
        ) as mock_sleep:
            gateway_service._throttle_outbound_send("gw-a", 1)
            gateway_service._throttle_outbound_send("gw-b", 1)
        # Neither call should have had to wait -- they're on separate buckets,
        # so any _sleep call it makes must be a zero-length no-op.
        for call in mock_sleep.call_args_list:
            assert call.args[0] == 0.0


class TestGatewayEventFailureHandling(unittest.TestCase):
    """GW-05/GW-06: an adapter that raises after a successful agent run
    (rather than fabricating a fake delivery id) must leave the Gateway Event
    at Failed -- never stuck at Running -- with the failure text redacted
    (GW-07) before it reaches frappe.log_error."""

    @patch("huf.ai.gateway_service.frappe")
    def test_real_teams_adapter_raising_on_missing_id_fails_the_event(self, mock_frappe):
        from huf.ai.gateway_adapters.teams import TeamsGatewayAdapter

        # frappe.ValidationError must be a real exception class for the
        # `except frappe.ValidationError` clause inside process_gateway_event
        # to even evaluate -- only its identity matters here, since the
        # adapter raises a plain ValueError that isn't an instance of it.
        mock_frappe.ValidationError = frappe.ValidationError
        mock_frappe.get_traceback.return_value = (
            "Traceback (most recent call last):\n"
            "ValueError: Microsoft Teams message delivery failed: {}"
        )

        mock_post = MagicMock()
        mock_post.return_value.json.return_value = {}  # no "id" in the response
        # Delivery is outbox-backed, so a direct send is the only path that can
        # see a response body; simulate that path raising on the missing id.
        real_adapter = TeamsGatewayAdapter(
            {"app_id": "appid", "app_password": "apppass", "tenant_id": "tenant"}, http_post=mock_post
        )
        real_adapter.send_reply = MagicMock(
            side_effect=ValueError("Microsoft Teams message delivery failed: {}")
        )

        event = MagicMock(
            name="GATEWAY-EVENT-0099",
            status="Queued",
            gateway="Support Teams",
            target_type="Agent",
            target_agent="Support Agent",
            message_text="hello",
            thread_id=None,
            conversation_id="conv1",
            sender_id="user1",
        )
        configured_gateway = gateway(name="Support Teams", provider="Microsoft Teams", execution_user="gateway-bot")
        # GW-08: the pre-gate authorizes as the Gateway's execution_user, so the
        # agent must be accessible to it (here: owned by it), not just guest-open.
        target_agent_doc = MagicMock(allow_guest=True, owner="gateway-bot")
        mock_frappe.get_doc.side_effect = [event, configured_gateway, target_agent_doc]
        mock_run = MagicMock(return_value={"agent_run_id": "AR-002", "response": "Hello back"})

        # Teams identity is fail-closed (no tenant/AAD id on this bare event); this
        # scenario is about delivery failure handling, so resolve the run user.
        with patch("huf.ai.gateway_webhook.get_gateway_adapter", return_value=real_adapter), patch(
            "huf.ai.gateways.hooks.call_first", return_value=None
        ), patch.dict(
            sys.modules, {"huf.ai.agent.integration": SimpleNamespace(run_agent_sync=mock_run)}
        ):
            with self.assertRaises(ValueError):
                gateway_service.process_gateway_event(event.name)

        mock_frappe.db.rollback.assert_called_once()
        mock_frappe.db.commit.assert_called_once()

        failed_calls = [
            c for c in event.db_set.call_args_list
            if isinstance(c.args[0], dict) and c.args[0].get("status") == "Failed"
        ]
        assert failed_calls, "event.db_set was never called with status=Failed"
        error_message = failed_calls[-1].args[0]["error_message"]
        assert "Microsoft Teams message delivery failed" in error_message

        # The Failed db_set must be the *last* status write, applied after
        # the rollback discarded any earlier partial state from this run.
        assert event.db_set.call_args_list[-1] == failed_calls[-1]
class TestGatewayAgentAdmissionIdentity(unittest.TestCase):
    """GW-08: gateway-routed Agent runs authorize as the Gateway's
    execution_user, not as Guest."""

    def _queued_agent_event(self):
        return MagicMock(
            name="GATEWAY-EVENT-0099",
            status="Queued",
            gateway="Support Telegram",
            target_type="Agent",
            target_agent="Support Agent",
            message_text="hello",
            thread_id="123",
            conversation_id="2000000001",
            sender_id="42",
        )

    @patch("huf.ai.gateway_service.frappe")
    def test_non_entitled_execution_user_is_rejected_at_the_pre_gate(self, mock_frappe):
        event = self._queued_agent_event()
        configured_gateway = gateway(execution_user="under-privileged-bot")
        # allow_guest is irrelevant now; entitlement of execution_user decides.
        target_agent_doc = MagicMock(allow_guest=True)
        mock_frappe.get_doc.side_effect = [event, configured_gateway, target_agent_doc]

        with patch("huf.ai.agent.access.check_agent_access", return_value=False) as mock_check:
            result = gateway_service.process_gateway_event(event.name)

        assert result == {"event_name": event.name, "status": "Rejected"}
        assert mock_check.call_args.args[1] == "under-privileged-bot"
        rejection = event.db_set.call_args.args[0]
        assert rejection["status"] == "Rejected"
        assert "under-privileged-bot" in rejection["error_message"]
        assert "Support Agent" in rejection["error_message"]
        # The run never started: no impersonation happened.
        mock_frappe.set_user.assert_not_called()

    @patch("huf.ai.gateway_service.frappe")
    @patch("huf.ai.gateway_webhook.send_gateway_reply")
    def test_allow_guest_zero_agent_is_reachable_when_execution_user_is_entitled(
        self, mock_send, mock_frappe
    ):
        """The GW-08 coupling is gone: running an Agent behind a Gateway no
        longer forces allow_guest=1, which is also the sole gate on the
        unauthenticated run_agent_sync / run_agent_sync_chat endpoints."""
        event = self._queued_agent_event()
        configured_gateway = gateway(execution_user="gateway-bot")
        target_agent_doc = MagicMock(allow_guest=False)
        mock_frappe.get_doc.side_effect = [event, configured_gateway, target_agent_doc]
        mock_run = MagicMock(return_value={"agent_run_id": "AR-099", "response": "hi"})
        mock_send.return_value = SimpleNamespace(provider_message_id="tg-1")

        with patch.dict(sys.modules, {"huf.ai.agent.integration": SimpleNamespace(run_agent_sync=mock_run)}), patch(
            "huf.ai.agent.access.check_agent_access", return_value=True
        ):
            result = gateway_service.process_gateway_event(event.name)

        assert result["status"] == "Succeeded"
        mock_frappe.set_user.assert_called_once_with("gateway-bot")


class TestSurvivingRunAgentSyncCheck(unittest.TestCase):
    """GW-08 acceptance: the load-bearing check is the one inside
    run_agent_sync, which runs under the execution_user set by
    process_gateway_event. A non-entitled execution_user is rejected there
    even if the gateway_service pre-gate were bypassed."""

    def _agent(self, **overrides):
        values = {
            "owner": "owner@example.com",
            "allow_guest": False,
            "allow_all_users": False,
            "allowed_users": [SimpleNamespace(user="entitled-bot")],
            "allowed_roles": [],
        }
        values.update(overrides)
        return SimpleNamespace(**values)

    def test_non_entitled_execution_user_rejected_by_assert_agent_access(self):
        """``assert_agent_access`` throws iff ``check_agent_access`` is False,
        so the predicate is the thing worth asserting here. (The throw itself
        goes through ``frappe.throw`` -> ``frappe.msgprint``, which needs a
        bound Frappe request context and so is only exercisable under
        ``bench run-tests``.)"""
        from huf.ai.agent import access as agent_access

        with patch("huf.ai.agent.access.frappe.get_roles", return_value=[]), patch(
            "huf.permissions.has_capability", return_value=False
        ):
            self.assertFalse(
                agent_access.check_agent_access(self._agent(), "under-privileged-bot")
            )

    def test_entitled_execution_user_accepted_by_assert_agent_access(self):
        from huf.ai.agent.access import assert_agent_access

        with patch("huf.ai.agent.access.frappe.get_roles", return_value=[]), patch(
            "huf.permissions.has_capability", return_value=False
        ):
            assert_agent_access(self._agent(), user="entitled-bot")

    def test_allow_guest_alone_does_not_entitle_a_named_execution_user(self):
        """Regression guard for the old semantics: under the Guest pre-gate an
        allow_guest=1 agent was reachable by any gateway regardless of
        execution_user. Under the execution_user model it is not."""
        from huf.ai.agent.access import check_agent_access

        agent = self._agent(allow_guest=True)
        with patch("huf.ai.agent.access.frappe.get_roles", return_value=[]), patch(
            "huf.permissions.has_capability", return_value=False
        ):
            self.assertFalse(check_agent_access(agent, "under-privileged-bot"))
            self.assertTrue(check_agent_access(agent, "Guest"))


class TestApproveGatewayPairingIntegration(IntegrationTestCase):
    """DB-backed coverage for the consolidated approval path (§7 of the plan):
    approve-by-code happy path, legacy entry_name still works, expired entry
    rejected, already-approved entry rejected, revoke, and the expires_at
    regression -- against a real Gateway Access Entry, not a mock."""

    def setUp(self):
        frappe.set_user("Administrator")
        self._gateway_names: list[str] = []

    def tearDown(self):
        frappe.db.delete("Gateway Access Entry", {"gateway": ["in", self._gateway_names]})
        for name in self._gateway_names:
            frappe.db.delete("Gateway", {"name": name})
        frappe.db.commit()

    def _make_gateway(self, name: str) -> None:
        frappe.get_doc(
            {
                "doctype": "Gateway",
                "gateway_name": name,
                "provider": "Telegram",
                "is_enabled": 0,
                "direct_policy": "Pairing",
            }
        ).insert(ignore_permissions=True)
        self._gateway_names.append(name)

    def _make_entry(self, gateway_name: str, *, state="Pending", expires_at=None, pairing_code="PAIR-TESTTEST") -> str:
        doc = frappe.get_doc(
            {
                "doctype": "Gateway Access Entry",
                "gateway": gateway_name,
                "entry_type": "Sender",
                "provider": "Telegram",
                "external_id": "999",
                "pairing_code": pairing_code,
                "state": state,
                "expires_at": expires_at,
                "display_label": "Sender 999",
            }
        ).insert(ignore_permissions=True)
        return doc.name

    def test_approve_by_code_happy_path_clears_expires_at(self):
        gw = "Test Approve By Code"
        self._make_gateway(gw)
        entry_name = self._make_entry(
            gw, expires_at=add_to_date(now_datetime(), minutes=60), pairing_code="PAIR-CAFEBEEF"
        )

        result = gateway_service.approve_gateway_pairing("pair-cafebeef", gateway=gw)

        assert result["state"] == "Approved"
        entry = frappe.get_doc("Gateway Access Entry", entry_name)
        assert entry.state == "Approved"
        assert entry.expires_at is None
        assert entry.approved_by == "Administrator"

    def test_approve_by_legacy_entry_name_still_works(self):
        gw = "Test Approve By Name"
        self._make_gateway(gw)
        entry_name = self._make_entry(gw, pairing_code="PAIR-BEEFCAFE")

        result = gateway_service.approve_gateway_access_entry(entry_name)

        assert result == {"name": entry_name, "state": "Approved"}
        assert frappe.db.get_value("Gateway Access Entry", entry_name, "state") == "Approved"

    def test_expired_entry_is_rejected(self):
        gw = "Test Expired Entry"
        self._make_gateway(gw)
        entry_name = self._make_entry(
            gw, expires_at=add_to_date(now_datetime(), minutes=-5), pairing_code="PAIR-DEADBEEF"
        )

        with self.assertRaises(frappe.ValidationError):
            gateway_service.approve_gateway_pairing("PAIR-DEADBEEF", gateway=gw)
        assert frappe.db.get_value("Gateway Access Entry", entry_name, "state") == "Pending"

    def test_already_approved_entry_is_rejected(self):
        gw = "Test Already Approved"
        self._make_gateway(gw)
        self._make_entry(gw, state="Approved", pairing_code="PAIR-DONEDONE")

        with self.assertRaises(frappe.ValidationError):
            gateway_service.approve_gateway_pairing("PAIR-DONEDONE")

    def test_unknown_code_is_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            gateway_service.approve_gateway_pairing("PAIR-NONE")

    def test_revoke_sets_state_and_timestamp(self):
        gw = "Test Revoke"
        self._make_gateway(gw)
        entry_name = self._make_entry(gw, pairing_code="PAIR-GONE")

        result = gateway_service.revoke_gateway_access_entry(entry_name)

        assert result["state"] == "Revoked"
        entry = frappe.get_doc("Gateway Access Entry", entry_name)
        assert entry.state == "Revoked"
        assert entry.revoked_at is not None

    def test_list_gateway_access_entries_filters_by_gateway_and_state(self):
        gw = "Test List Entries"
        self._make_gateway(gw)
        self._make_entry(gw, pairing_code="PAIR-LIST")

        pending = gateway_service.list_gateway_access_entries(gateway=gw, state="Pending")
        approved = gateway_service.list_gateway_access_entries(gateway=gw, state="Approved")

        # admins see the full code to compare with the one the sender reads out
        assert [row["pairing_code"] for row in pending] == ["PAIR-LIST"]
        assert approved == []


class TestWhatsAppGatewayService(unittest.TestCase):
    """T3: window-closed handling, conversation continuity, sender normalisation, media."""

    @staticmethod
    def _event(**overrides):
        values = dict(
            name="GATEWAY-EVENT-WA1",
            status="Queued",
            gateway="WA",
            target_type="Agent",
            target_agent="Support Agent",
            message_text="hello",
            thread_id="",
            conversation_id="1234567890",
            sender_id="1234567890",
            provider_event_id="wamid.in",
            reply_message_id="",
            raw_payload={"message": {"type": "text", "text": {"body": "hello"}}, "quoted_message_id": "wamid.prev"},
        )
        values.update(overrides)
        return MagicMock(**values)

    def _process(self, mock_frappe, event, send_side_effect=None, send_return=None):
        mock_frappe.ValidationError = frappe.ValidationError
        mock_frappe.get_traceback.return_value = "tb"
        configured = gateway(name="WA", provider="WhatsApp", execution_user="bot", whatsapp_account="")
        mock_frappe.get_doc.side_effect = [event, configured, MagicMock(allow_guest=True, owner="bot")]
        mock_run = MagicMock(return_value={"agent_run_id": "AR-1", "response": "hi back"})
        with patch.dict(sys.modules, {"huf.ai.agent.integration": SimpleNamespace(run_agent_sync=mock_run)}), patch(
            "huf.ai.gateway_webhook.send_gateway_parts", side_effect=send_side_effect, return_value=send_return
        ), patch("huf.ai.gateway_service.is_opted_out", return_value=False), patch(
            "huf.ai.gateway_service._save_whatsapp_media", return_value=[]
        ):
            result = gateway_service.process_gateway_event(event.name)
        return result, mock_run

    @patch("huf.ai.gateway_service.frappe")
    def test_window_closed_marks_event_failed_with_operator_message(self, mock_frappe):
        from huf.ai.gateway_adapters.whatsapp import WhatsAppWindowClosed

        event = self._event()
        result, _ = self._process(
            mock_frappe, event, send_side_effect=WhatsAppWindowClosed("24-hour customer-service window is closed")
        )
        assert result["status"] == "Failed"
        failed = [c.args[0] for c in event.db_set.call_args_list if isinstance(c.args[0], dict) and c.args[0].get("status") == "Failed"]
        assert failed and "window is closed" in failed[-1]["error_message"]
        mock_frappe.db.rollback.assert_not_called()  # handled, not re-raised -> no retry loop

    @patch("huf.ai.gateway_service.frappe")
    def test_fallback_template_delivery_is_noted_but_stays_succeeded(self, mock_frappe):
        event = self._event()
        delivery = SimpleNamespace(provider_message_id="wamid.t", provider_response={"fallback_template_sent": True})
        result, _ = self._process(mock_frappe, event, send_return=delivery)
        assert result["status"] == "Succeeded"
        final = [c.args[0] for c in event.db_set.call_args_list if isinstance(c.args[0], dict) and c.args[0].get("status") == "Succeeded"]
        assert final[-1]["error_message"] == (
            "Fallback template sent; agent reply suppressed (24h window closed)"
        )

    @patch("huf.ai.gateway_service.frappe")
    def test_normal_delivery_has_no_error_note(self, mock_frappe):
        event = self._event()
        delivery = SimpleNamespace(provider_message_id="wamid.o", provider_response={})
        self._process(mock_frappe, event, send_return=delivery)
        final = [c.args[0] for c in event.db_set.call_args_list if isinstance(c.args[0], dict) and c.args[0].get("status") == "Succeeded"]
        assert "error_message" not in final[-1]

    @patch("huf.ai.gateway_service.frappe")
    def test_bridge_error_marks_event_failed(self, mock_frappe):
        from huf.ai.gateway_adapters.whatsapp_bridge import BridgeError

        event = self._event()
        result, _ = self._process(
            mock_frappe, event, send_side_effect=BridgeError({"success": False, "error": "no_account"})
        )
        assert result["status"] == "Failed"
        assert "no_account" in result["error"]

    @patch("huf.ai.gateway_service.frappe")
    def test_quoted_reply_reuses_the_same_conversation_key(self, mock_frappe):
        event = self._event()
        _, mock_run = self._process(mock_frappe, event, send_return=SimpleNamespace(provider_message_id="wamid.out"))
        assert mock_run.call_args.kwargs["external_id"] == "1234567890"
        assert mock_run.call_args.kwargs["channel_id"] == "gateway:WA"

    @patch("huf.ai.gateway_service.frappe")
    def test_non_whatsapp_provider_never_resolves_whatsapp_errors(self, mock_frappe):
        assert gateway_service._whatsapp_send_errors("VK") == ()
        assert len(gateway_service._whatsapp_send_errors("WhatsApp")) == 2

    @patch("huf.ai.gateway_service.frappe")
    def test_has_access_entry_normalises_whatsapp_sender(self, mock_frappe):
        mock_frappe.get_all.return_value = ["GAE-1"]
        assert gateway_service._has_access_entry(gateway(name="WA", provider="WhatsApp"), "Sender", "+1 (234) 567-890")
        assert mock_frappe.get_all.call_args.kwargs["filters"]["external_id"] == "1234567890"

    @patch("huf.ai.gateway_service.frappe")
    def test_has_access_entry_leaves_other_providers_untouched(self, mock_frappe):
        mock_frappe.get_all.return_value = []
        gateway_service._has_access_entry(gateway(), "Sender", "+42 ")
        assert mock_frappe.get_all.call_args.kwargs["filters"]["external_id"] == "+42 "

    @patch("huf.ai.gateway_service.frappe")
    def test_save_whatsapp_media_attaches_private_sanitised_file(self, mock_frappe):
        event = self._event(raw_payload={"message": {"type": "image", "image": {"id": "MID"}}})
        file_doc = MagicMock(file_url="/private/files/x.jpg")
        mock_frappe.get_doc.return_value.insert.return_value = file_doc
        content = {"content": b"abc", "mime_type": "image/jpeg", "filename": "../../etc/pa ss<wd>.jpg"}
        with patch("huf.ai.gateway_adapters.whatsapp_bridge.download_media", return_value=content) as dl:
            saved = gateway_service._save_whatsapp_media(event, gateway(provider="WhatsApp", whatsapp_account="Acct"))
        assert saved == ["/private/files/x.jpg"]
        assert dl.call_args.args == ("Acct", "MID")
        doc = mock_frappe.get_doc.call_args.args[0]
        assert doc["is_private"] == 1
        assert doc["attached_to_doctype"] == "Gateway Event"
        assert doc["file_name"] == "pa_ss_wd_.jpg"

    def test_scrub_pii_masks_sender_phone_and_drops_signed_media_url(self):
        from huf.ai.gateway_adapters import whatsapp_inbound as inbound

        msg = {
            "from": "919738688741",
            "id": "wamid.X",
            "type": "image",
            "context": {"from": "919738688741", "id": "wamid.Y"},
            "image": {
                "id": "MID",
                "mime_type": "image/jpeg",
                "url": "https://lookaside.fbsbx.com/whatsapp_business/attachments/?mid=1&access_token=EAAB123secret",
            },
        }
        out = inbound.scrub_pii(msg)
        blob = json.dumps(out)
        assert "919738688741" not in blob
        assert "access_token" not in blob and "lookaside" not in blob
        assert out["from"] == "***8741" and out["context"]["from"] == "***8741"
        assert out["image"] == {"id": "MID", "mime_type": "image/jpeg"}
        assert msg["from"] == "919738688741"  # input untouched

    @patch("huf.ai.gateway_service.frappe")
    def test_unrouted_media_is_queued_not_downloaded_inline(self, mock_frappe):
        event = self._event(raw_payload={"message": {"type": "image", "image": {"id": "MID"}}})
        event.name = "EVT-1"
        event.provider_event_id = "wamid.A"
        with patch.object(gateway_service, "_save_event_media", side_effect=AssertionError("inline download")) as save:
            note = gateway_service._keep_unrouted_media(gateway(provider="WhatsApp"), event, "no route")
        save.assert_not_called()
        assert note == "no route; inbound media pending"
        kwargs = mock_frappe.enqueue.call_args.kwargs
        assert mock_frappe.enqueue.call_args.args[0] == "huf.ai.gateway_service.store_unrouted_media"
        assert kwargs["event_name"] == "EVT-1" and kwargs["enqueue_after_commit"] is True
        assert kwargs["job_id"] == "huf_gw_unrouted_media:wamid.A" and kwargs["deduplicate"] is True

    @patch("huf.ai.gateway_service.frappe")
    def test_unrouted_media_enqueue_failure_never_raises(self, mock_frappe):
        mock_frappe.enqueue.side_effect = RuntimeError("redis down")
        event = self._event(raw_payload={"message": {"type": "image", "image": {"id": "MID"}}})
        note = gateway_service._keep_unrouted_media(gateway(provider="WhatsApp"), event, "no route")
        assert note == "no route; inbound media not stored: could not queue the download"

    @patch("huf.ai.gateway_service.frappe")
    def test_unrouted_media_is_stored_and_noted(self, mock_frappe):
        event = self._event(raw_payload={"message": {"type": "image", "image": {"id": "MID"}}})
        with patch.object(gateway_service, "_save_event_media", return_value=["/private/files/x.jpg"]) as save:
            note = gateway_service._store_unrouted_media_now(gateway(provider="WhatsApp"), event, "no route")
        save.assert_called_once()
        assert note == "no route; inbound media stored: /private/files/x.jpg"

    @patch("huf.ai.gateway_service.frappe")
    def test_unrouted_media_that_cannot_be_stored_records_the_reason(self, mock_frappe):
        mock_frappe.flags.gateway_media_skip_reason = "media_too_large"
        event = self._event(raw_payload={"message": {"type": "image", "image": {"id": "MID"}}})
        with patch.object(gateway_service, "_save_event_media", return_value=[]):
            note = gateway_service._store_unrouted_media_now(gateway(provider="WhatsApp"), event, "no route")
        assert note == "no route; inbound media not stored: media_too_large"

    @patch("huf.ai.gateway_service.frappe")
    def test_unrouted_text_event_is_untouched(self, mock_frappe):
        event = self._event(raw_payload={"message": {"type": "text", "text": {"body": "hi"}}})
        with patch.object(gateway_service, "_save_event_media") as save:
            assert gateway_service._keep_unrouted_media(gateway(provider="WhatsApp"), event, "no route") == "no route"
        save.assert_not_called()
        mock_frappe.enqueue.assert_not_called()

    @patch("huf.ai.gateway_service.frappe")
    def test_store_unrouted_media_job_is_idempotent_and_never_raises(self, mock_frappe):
        event = self._event(raw_payload={"message": {"type": "image", "image": {"id": "MID"}}})
        event.error_message = "no route; inbound media pending"
        mock_frappe.get_doc.return_value = event
        with patch.object(gateway_service, "_save_event_media", return_value=["/private/files/x.jpg"]) as save:
            gateway_service.store_unrouted_media("EVT-1")
            event.error_message = "no route; inbound media stored: /private/files/x.jpg"
            gateway_service.store_unrouted_media("EVT-1")  # replay: already finalised
        assert save.call_count == 1
        event.db_set.assert_called_once_with("error_message", "no route; inbound media stored: /private/files/x.jpg")
        mock_frappe.get_doc.side_effect = RuntimeError("gone")
        gateway_service.store_unrouted_media("EVT-1")  # a failed job is logged, not raised

    @patch("huf.ai.gateway_service.frappe")
    def test_save_whatsapp_media_failure_is_non_fatal(self, mock_frappe):
        event = self._event(raw_payload={"message": {"type": "image", "image": {"id": "MID"}}})
        with patch("huf.ai.gateway_adapters.whatsapp_bridge.download_media", side_effect=ValueError("media_too_large")):
            assert gateway_service._save_whatsapp_media(event, gateway(provider="WhatsApp")) == []

    @patch("huf.ai.gateway_service.frappe")
    def test_approval_welcome_window_closed_keeps_approval(self, mock_frappe):
        from huf.ai.gateway_adapters.whatsapp import WhatsAppWindowClosed

        assert gateway_service._whatsapp_send_errors("WhatsApp")[0] is WhatsAppWindowClosed
        text = gateway_service._whatsapp_error_text(WhatsAppWindowClosed("window closed"))
        assert "window closed" in text

    def _test_send(self, mock_frappe, adapter, *, window_open=False, **gateway_fields):
        mock_frappe.has_permission.return_value = True
        mock_frappe.get_doc.return_value = SimpleNamespace(
            name="WA", is_enabled=1, provider="WhatsApp", integration_settings="IS-1", **gateway_fields
        )
        with (
            patch("huf.ai.gateway_webhook.get_gateway_adapter", return_value=adapter),
            patch(
                "huf.ai.gateway_adapters.whatsapp_bridge.window_state", return_value={"open": window_open}
            ),
        ):
            return gateway_service.test_gateway_send("WA", "1234567890")

    @patch("huf.ai.gateway_service.frappe")
    def test_test_send_inside_window_sends_text(self, mock_frappe):
        adapter = MagicMock()
        adapter.send_reply.return_value = OutboundDelivery(provider_message_id="wamid.1")
        result = self._test_send(mock_frappe, adapter, window_open=True)
        assert result["success"] is True
        adapter.send_reply.assert_called_once()
        adapter.send_template.assert_not_called()
        assert "wamid.1" in result["provider_response"]

    @patch("huf.ai.gateway_service.frappe")
    def test_test_send_outside_window_uses_hello_world_template(self, mock_frappe):
        """A fresh number has no open window: the test must still reach the phone."""
        adapter = MagicMock()
        adapter.send_template.return_value = OutboundDelivery(provider_message_id="wamid.2")
        result = self._test_send(mock_frappe, adapter)
        assert result["success"] is True
        adapter.send_reply.assert_not_called()
        assert adapter.send_template.call_args.args[:3] == ("1234567890", "hello_world", "en_US")
        assert "hello_world" in result["message"]

    @patch("huf.ai.gateway_service.frappe")
    def test_test_send_outside_window_prefers_fallback_template(self, mock_frappe):
        adapter = MagicMock()
        adapter.send_reply.return_value = OutboundDelivery(provider_message_id="wamid.3")
        result = self._test_send(mock_frappe, adapter, fallback_template="order_update")
        assert result["success"] is True
        adapter.send_template.assert_not_called()
        assert "order_update" in result["message"]

    @patch("huf.ai.gateway_service.frappe")
    def test_test_send_reports_window_closed_explicitly(self, mock_frappe):
        from huf.ai.gateway_adapters.whatsapp import WhatsAppWindowClosed

        adapter = MagicMock()
        adapter.send_reply.side_effect = WhatsAppWindowClosed("window closed for 1234567890")
        result = self._test_send(mock_frappe, adapter, fallback_template="order_update")
        assert result["success"] is False
        assert "window closed" in result["message"]


class TestAgentRunFailureClassification(unittest.TestCase):
    """FIX-E: failed/errored/empty agent runs are never sendable replies."""

    def test_success_with_text_is_not_a_failure(self):
        self.assertIsNone(gateway_service._agent_run_failure({"success": True, "response": "hi"}))
        self.assertIsNone(gateway_service._agent_run_failure({"response": "hi", "agent_run_id": "r"}))

    def test_failed_run_with_kind(self):
        code, reason = gateway_service._agent_run_failure(
            {"success": False, "error": "x ?key=abcSECRET123", "error_kind": "quota_exceeded"}
        )
        self.assertEqual(code, "provider_quota_exceeded")
        self.assertNotIn("abcSECRET123", reason)

    def test_failed_run_unknown_or_missing_kind(self):
        self.assertEqual(gateway_service._agent_run_failure({"success": False, "error": "e"})[0], "agent_run_failed")
        self.assertEqual(
            gateway_service._agent_run_failure({"success": False, "error_kind": "unknown"})[0], "agent_run_failed"
        )

    def test_empty_or_non_dict_result(self):
        self.assertEqual(gateway_service._agent_run_failure({"response": " "})[0], "agent_run_failed")
        self.assertEqual(gateway_service._agent_run_failure(None)[0], "agent_run_failed")
