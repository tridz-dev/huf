"""D1 allowlist message for System Managers; Test connection never creates anything on the server."""

import unittest
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.knowledge.api import connection


def _call(values, roles=("Guest",), resolved=("93.184.216.34",), conf=None):
	with (
		patch.object(connection.frappe, "has_permission", return_value=True),
		patch.object(connection.frappe, "get_roles", return_value=list(roles)),
		patch.object(connection.frappe, "conf", conf or {}, create=True),
		patch("huf.ai.outbound.ssrf.socket.getaddrinfo", return_value=[(2, 1, 6, "", (ip, 0)) for ip in resolved]),
		patch.object(connection, "get_backend") as gb,
	):
		return connection.test_connection(values), gb


class TestAllowlistMessage(unittest.TestCase):
	PRIVATE = {"knowledge_type": "pgvector", "pgvector_host": "10.0.0.5"}

	def test_system_manager_sees_key_and_command(self):
		out, gb = _call(self.PRIVATE, roles=("System Manager",), resolved=("10.0.0.5",))
		self.assertFalse(out["ok"])
		self.assertIn("huf_knowledge_allowed_hosts", out["message"])
		self.assertIn("bench --site", out["message"])
		self.assertIn("set-config -p huf_knowledge_allowed_hosts", out["message"])
		self.assertIn("""'["127.0.0.1"]'""", out["message"])
		gb.assert_not_called()

	def test_other_users_keep_generic_message(self):
		out, _gb = _call(self.PRIVATE, roles=("Knowledge User",), resolved=("10.0.0.5",))
		self.assertEqual(out["message"], connection.BLOCKED)
		self.assertNotIn("huf_knowledge_allowed_hosts", out["message"])

	def test_ssrf_protection_unchanged_for_admins(self):
		for host in ("127.0.0.1", "169.254.169.254", "10.0.0.5"):
			out, gb = _call({"knowledge_type": "pgvector", "pgvector_host": host}, roles=("System Manager",), resolved=(host,))
			self.assertFalse(out["ok"])
			gb.assert_not_called()


class TestReadOnlyProbe(unittest.TestCase):
	def test_weaviate_probe_lists_but_never_creates(self):
		client = MagicMock()
		client.is_ready.return_value = True
		with patch("weaviate.connect_to_custom", return_value=client) as connect:
			out, gb = _call({"knowledge_type": "weaviate", "advanced_config": {"weaviate_host": "wv.example.com"}})
		self.assertTrue(out["ok"], out)
		self.assertEqual(connect.call_args.kwargs["http_host"], "wv.example.com")
		client.collections.list_all.assert_called_once()
		client.collections.create.assert_not_called()
		client.collections.create_from_dict.assert_not_called()
		client.close.assert_called_once()
		gb.assert_not_called()  # no backend initialize, which would create Huf_connectiontest

	def test_weaviate_not_ready_is_a_failure(self):
		client = MagicMock()
		client.is_ready.return_value = False
		with patch("weaviate.connect_to_custom", return_value=client):
			out, _gb = _call({"knowledge_type": "weaviate", "advanced_config": {"weaviate_host": "wv.example.com"}})
		self.assertFalse(out["ok"])
		client.collections.create_from_dict.assert_not_called()

	def test_chroma_server_probe_only_heartbeats(self):
		client = MagicMock()
		with patch("chromadb.HttpClient", return_value=client) as http:
			out, gb = _call({"knowledge_type": "chroma", "chroma_mode": "Server", "chroma_host": "chroma.example.com", "chroma_port": 8001})
		self.assertTrue(out["ok"], out)
		self.assertEqual(http.call_args.kwargs["host"], "chroma.example.com")
		client.heartbeat.assert_called_once()
		client.get_or_create_collection.assert_not_called()
		client.create_collection.assert_not_called()
		gb.assert_not_called()

	def test_probe_failure_is_friendly(self):
		with patch("chromadb.HttpClient", side_effect=ConnectionError("refused 10.1.1.1")):
			out, _gb = _call({"knowledge_type": "chroma", "chroma_mode": "Server", "chroma_host": "chroma.example.com"})
		self.assertFalse(out["ok"])
		self.assertNotIn("10.1.1.1", out["message"])
