"""U-10 backend: hub provider status for HUF Inference and orchestrator preference."""

import unittest
from unittest.mock import MagicMock, patch

from huf.ai import hub_api
from huf.ai.app_seeding import hub_orchestrator
from huf.ai.huf_inference.client import HufInferenceError

H = "huf.ai.hub_api"
O = "huf.ai.app_seeding.hub_orchestrator"



def _row(name):
    import frappe

    return frappe._dict(name=name, provider_name=name, provider_brand="x", is_local_llm=0, url=None)


class TestProviderStatusHufInference(unittest.TestCase):
    def _run(self, keyed, client=None):
        rows = [_row("HUF Inference"), _row("OpenAI")]
        with patch(f"{H}._require_agent_read"), patch(f"{H}.frappe.get_all", side_effect=[[], rows]), patch(
            f"{H}._provider_has_key", side_effect=lambda n: n in keyed
        ), patch("huf.ai.huf_inference.api._client", return_value=client):
            return {r["name"]: r for r in hub_api.get_provider_status()}

    def test_connected_reports_balance(self):
        client = MagicMock()
        client.get_balance.return_value = {"balance_usd_micros": 7_500_000}
        out = self._run({"HUF Inference", "OpenAI"}, client)
        self.assertEqual(out["HUF Inference"]["huf_inference"], {"connected": True, "balance_usd": 7.5})
        self.assertNotIn("huf_inference", out["OpenAI"])

    def test_not_connected_has_no_balance_and_no_gateway_call(self):
        client = MagicMock()
        out = self._run({"OpenAI"}, client)
        self.assertEqual(out["HUF Inference"]["huf_inference"], {"connected": False, "balance_usd": None})
        client.get_balance.assert_not_called()

    def test_gateway_error_keeps_connected(self):
        client = MagicMock()
        client.get_balance.side_effect = HufInferenceError("upstream_unavailable", "down")
        out = self._run({"HUF Inference"}, client)
        self.assertEqual(out["HUF Inference"]["huf_inference"], {"connected": True, "balance_usd": None})

    def test_byok_only_site_rows_unchanged(self):
        with patch(f"{H}._require_agent_read"), patch(f"{H}.frappe.get_all", side_effect=[[], [_row("OpenAI")]]), patch(
            f"{H}._provider_has_key", return_value=True
        ):
            rows = hub_api.get_provider_status()
        self.assertEqual(set(rows[0]), {"name", "provider_name", "provider_brand", "configured", "is_local_llm", "model_count"})


class TestOrchestratorPrefersHufInference(unittest.TestCase):
    def test_prefers_huf_inference_when_connected(self):
        with patch(f"{O}._provider_has_key", side_effect=lambda n: n in {"HUF Inference", "OpenAI"}), patch(
            f"{O}.frappe.get_all", return_value=["OpenAI", "HUF Inference"]
        ):
            self.assertEqual(hub_orchestrator._find_keyed_provider(), "HUF Inference")

    def test_falls_back_to_first_keyed_without_connection(self):
        with patch(f"{O}._provider_has_key", side_effect=lambda n: n == "OpenAI"), patch(
            f"{O}.frappe.get_all", return_value=["OpenAI", "HUF Inference"]
        ):
            self.assertEqual(hub_orchestrator._find_keyed_provider(), "OpenAI")
