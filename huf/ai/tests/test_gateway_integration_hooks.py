"""Unit tests for GW-03 (gateway webhook auth exemption) and GW-12
(Gateway/Integration doctype family permission overrides), both implemented
directly in `huf/hooks.py` per this fix's file-scope constraints.

These are pure unit tests against the hook functions using unittest.mock --
they do not require a live Frappe site/bench.

Run with:
  bench --site <site> run-tests --app huf --module huf.ai.tests.test_gateway_integration_hooks
"""

import unittest
from unittest.mock import MagicMock, patch

from huf import hooks


class TestExemptGatewayWebhookAuth(unittest.TestCase):
    """GW-03: exempt_gateway_webhook_auth must let both Teams ingress
    routes (and no others) past Frappe core's terminal validate_auth()
    two-part-Authorization-header check, without performing any real
    verification itself -- that remains each view's own responsibility."""

    @patch("frappe.set_user")
    @patch("frappe.get_request_header")
    @patch("frappe.session")
    @patch("frappe.local")
    def test_bot_framework_bearer_header_is_exempted(
        self, mock_local, mock_session, mock_header, mock_set_user
    ):
        mock_session.user = ""
        mock_local.form_dict = {"cmd": "huf.ai.gateway_webhook.handle_gateway_webhook"}
        mock_header.return_value = "Bearer some-bot-framework-token"

        hooks.exempt_gateway_webhook_auth()

        mock_set_user.assert_called_once_with(hooks.GATEWAY_WEBHOOK_AUTH_IDENTITY)

    @patch("frappe.set_user")
    @patch("frappe.get_request_header")
    @patch("frappe.session")
    @patch("frappe.local")
    def test_teams_outgoing_webhook_hmac_header_is_exempted(
        self, mock_local, mock_session, mock_header, mock_set_user
    ):
        mock_session.user = "Guest"
        mock_local.form_dict = {"cmd": "huf.ai.tools.teams_webhook.handle_teams_outgoing_webhook"}
        mock_header.return_value = "HMAC c29tZS1oYXNo"

        hooks.exempt_gateway_webhook_auth()

        mock_set_user.assert_called_once_with(hooks.GATEWAY_WEBHOOK_AUTH_IDENTITY)

    @patch("frappe.set_user")
    @patch("frappe.get_request_header")
    @patch("frappe.session")
    @patch("frappe.local")
    def test_unrelated_two_part_header_is_not_exempted(
        self, mock_local, mock_session, mock_header, mock_set_user
    ):
        """A two-part Authorization header on any route not in the
        allowlist must be a strict no-op -- this hook must not weaken auth
        on any other route."""
        mock_session.user = ""
        mock_local.form_dict = {"cmd": "some.other.app.method"}
        mock_header.return_value = "Bearer some-token"

        hooks.exempt_gateway_webhook_auth()

        mock_set_user.assert_not_called()

    @patch("frappe.set_user")
    @patch("frappe.get_request_header")
    @patch("frappe.session")
    @patch("frappe.local")
    def test_already_authenticated_session_is_left_alone(
        self, mock_local, mock_session, mock_header, mock_set_user
    ):
        mock_session.user = "someone@example.com"
        mock_local.form_dict = {"cmd": "huf.ai.gateway_webhook.handle_gateway_webhook"}
        mock_header.return_value = "Bearer some-token"

        hooks.exempt_gateway_webhook_auth()

        mock_set_user.assert_not_called()

    @patch("frappe.set_user")
    @patch("frappe.get_request_header")
    @patch("frappe.session")
    @patch("frappe.local")
    def test_single_part_authorization_header_is_not_exempted(
        self, mock_local, mock_session, mock_header, mock_set_user
    ):
        """Frappe core's terminal check only fires for a two-part header;
        this hook should not touch the session for anything else."""
        mock_session.user = ""
        mock_local.form_dict = {"cmd": "huf.ai.gateway_webhook.handle_gateway_webhook"}
        mock_header.return_value = "not-a-two-part-header"

        hooks.exempt_gateway_webhook_auth()

        mock_set_user.assert_not_called()


class TestGatewayIntegrationPermissions(unittest.TestCase):
    """GW-12: Gateway/Integration doctype family is blocked entirely from
    the generic /api/resource/<DocType> surface for anyone but a System
    Manager -- these doctypes are meant to be driven exclusively through
    gateway_service.py/integration_utils.py's bespoke whitelisted methods,
    which do not call these hooks."""

    @patch("frappe.get_roles", return_value=["System Manager"])
    @patch("frappe.session")
    def test_system_manager_sees_no_extra_restriction(self, mock_session, mock_get_roles):
        mock_session.user = "admin@example.com"

        assert hooks.get_gateway_integration_permission_query_conditions() is None

    @patch("frappe.get_roles", return_value=["Huf User"])
    @patch("frappe.session")
    def test_generic_read_role_user_is_fully_filtered_out(self, mock_session, mock_get_roles):
        """A user with a generic DocType-level read role (not System
        Manager) must be filtered to zero rows, not just the rows they
        'shouldn't' see -- these doctypes have no per-user row concept at
        all on this surface."""
        mock_session.user = "user@example.com"

        assert hooks.get_gateway_integration_permission_query_conditions() == "1=0"

    @patch("frappe.get_roles", return_value=["System Manager"])
    def test_has_permission_allows_system_manager(self, mock_get_roles):
        doc = MagicMock()
        assert hooks.has_permission_gateway_integration(doc, ptype="read", user="admin@example.com") is True

    @patch("frappe.get_roles", return_value=["Huf User"])
    def test_has_permission_denies_generic_role_user(self, mock_get_roles):
        """A non-System-Manager user who otherwise holds a generic DocType
        read role permission must still be denied single-document access
        via the generic REST surface for every doctype in the family."""
        doc = MagicMock()
        for doctype_label in (
            "Gateway",
            "Gateway Access Entry",
            "Gateway Event",
            "Gateway Binding",
            "Integration Settings",
            "Integration Service",
            "Integration Credential",
        ):
            with self.subTest(doctype=doctype_label):
                assert (
                    hooks.has_permission_gateway_integration(doc, ptype="read", user="user@example.com")
                    is False
                )

    def test_all_gateway_integration_doctypes_are_registered(self):
        """The hooks dicts must actually cover the full doctype family --
        this is the concrete regression check for PR #714 leaving these 7
        doctypes off both hook dicts."""
        expected = {
            "Gateway",
            "Gateway Access Entry",
            "Gateway Event",
            "Gateway Binding",
            "Integration Settings",
            "Integration Service",
            "Integration Credential",
        }
        assert expected.issubset(hooks.permission_query_conditions.keys())
        assert expected.issubset(hooks.has_permission.keys())
        for doctype_label in expected:
            assert (
                hooks.permission_query_conditions[doctype_label]
                == "huf.hooks.get_gateway_integration_permission_query_conditions"
            )
            assert hooks.has_permission[doctype_label] == "huf.hooks.has_permission_gateway_integration"
