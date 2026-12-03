"""Risk fixes: connection-test host guard, capped retries, short URL preview cache. Mock-based, no DB rows."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.knowledge.api import connection, preview, problems
from huf.ai.knowledge.insights import overview


class TestConnectionHostGuard(unittest.TestCase):
	def _call(self, values, resolved=("93.184.216.34",), conf=None):
		with (
			patch.object(connection.frappe, "has_permission", return_value=True),
			patch.object(connection.frappe, "get_roles", return_value=["Guest"]),
			patch.object(connection.frappe, "conf", conf or {}, create=True),
			patch(
				"huf.ai.outbound.ssrf.socket.getaddrinfo",
				return_value=[(2, 1, 6, "", (ip, 0)) for ip in resolved],
			),
			patch.object(connection, "get_backend") as gb,
			patch.object(connection, "_readonly_probe", return_value=None),  # real probes are covered in test_connection_probe
		):
			gb.return_value.return_value.health_check.return_value = (True, "")
			return connection.test_connection(values), gb

	def test_private_pgvector_host_is_refused_without_connecting(self):
		for host in ("127.0.0.1", "169.254.169.254", "10.0.0.5"):
			out, gb = self._call({"knowledge_type": "pgvector", "pgvector_host": host}, resolved=(host,))
			self.assertFalse(out["ok"])
			gb.assert_not_called()

	def test_blank_host_means_localhost_and_is_refused(self):
		out, gb = self._call({"knowledge_type": "chroma", "chroma_mode": "Server"}, resolved=("127.0.0.1",))
		self.assertFalse(out["ok"])
		gb.assert_not_called()

	def test_chroma_private_host_and_advanced_url_refused(self):
		out, _gb = self._call(
			{"knowledge_type": "chroma", "chroma_mode": "Server", "chroma_host": "db.internal"},
			resolved=("10.1.1.1",),
		)
		self.assertFalse(out["ok"])
		out, gb = self._call(
			{"knowledge_type": "weaviate", "advanced_config": '{"url": "http://169.254.169.254"}'},
			resolved=("169.254.169.254",),
		)
		self.assertFalse(out["ok"])
		gb.assert_not_called()

	def test_weaviate_and_redis_host_keys_are_checked(self):
		for ktype, key in (("weaviate", "weaviate_host"), ("redis", "redis_host")):
			out, gb = self._call(
				{"knowledge_type": ktype, "advanced_config": {key: "10.0.0.7"}}, resolved=("10.0.0.7",)
			)
			self.assertFalse(out["ok"], ktype)
			gb.assert_not_called()
			out, gb = self._call({"knowledge_type": ktype}, resolved=("127.0.0.1",))
			self.assertFalse(out["ok"], f"{ktype} blank host is localhost")
			gb.assert_not_called()
			out, gb = self._call({"knowledge_type": ktype, "advanced_config": {key: "db.example.com"}})
			self.assertTrue(out["ok"], ktype)

	def test_public_host_connects(self):
		out, gb = self._call({"knowledge_type": "pgvector", "pgvector_host": "db.example.com"})
		self.assertTrue(out["ok"])
		gb.assert_called_once()

	def test_admin_allowlist_permits_private_host(self):
		conf = {"huf_knowledge_allowed_hosts": ["pg.internal"]}
		out, _gb = self._call(
			{"knowledge_type": "pgvector", "pgvector_host": "pg.internal"}, resolved=("10.0.0.9",), conf=conf
		)
		self.assertTrue(out["ok"])

	def test_site_postgres_mode_has_no_host_to_check(self):
		out, _gb = self._call(
			{
				"knowledge_type": "pgvector",
				"pgvector_connection_mode": "Site PostgreSQL",
				"pgvector_host": "127.0.0.1",
			},
			resolved=("127.0.0.1",),
		)
		self.assertTrue(out["ok"])


class TestRetryCaps(unittest.TestCase):
	def test_retry_problems_needs_scope_or_confirmation(self):
		with patch.object(problems.frappe, "has_permission", return_value=True):
			with self.assertRaises(frappe.ValidationError):
				problems.retry_problems()

	def test_retry_problems_caps_and_checks_each_source(self):
		rows = [{"id": f"I{i}", "source": "S1" if i % 2 else "S2"} for i in range(250)]
		groups = [{"id": "failed:all", "kind": "failed", "rows": rows}]

		def perm(doctype, ptype=None, doc=None, **_kw):
			return doc != "S2"

		with (
			patch.object(problems.frappe, "has_permission", side_effect=perm),
			patch.object(problems, "_collect", return_value=groups),
			patch.object(problems.frappe.db, "get_value", return_value=None),
			patch.object(problems.frappe.db, "set_value"),
			patch.object(problems.frappe.db, "commit"),
			patch.object(problems.frappe, "enqueue") as enq,
		):
			out = problems.retry_problems(confirm_all=1)
			self.assertEqual(out["retried"] + out["skipped"], problems.MAX_RETRY)
			self.assertEqual(out["remaining"], 150)
			self.assertEqual(enq.call_count, out["retried"])
			out = problems.retry_problems(knowledge_source="S1")
			self.assertEqual(out["retried"], 100)
			self.assertEqual(out["remaining"], 25)

	def test_retry_failed_inputs_needs_scope_and_checks_each_input(self):
		with patch.object(overview.frappe, "has_permission", return_value=True):
			with self.assertRaises(frappe.ValidationError):
				overview.retry_failed_inputs()
		bad, good = MagicMock(), MagicMock()
		bad.check_permission.side_effect = frappe.PermissionError("no")
		docs = {"A": bad, "B": good}
		with (
			patch.object(overview.frappe, "has_permission", return_value=True),
			patch.object(overview.frappe, "get_list", return_value=["A", "B"]) as gl,
			patch.object(overview.frappe, "get_doc", side_effect=lambda _dt, n: docs[n]),
			patch.object(overview.frappe, "log_error") as log_error,
		):
			out = overview.retry_failed_inputs(inputs='["A", "B"]')
		log_error.assert_called_once()  # the real exception is logged, the user only sees friendly text
		self.assertEqual(out["queued"], ["B"])
		self.assertEqual(out["failed"][0]["name"], "A")
		bad.queue_processing.assert_not_called()
		self.assertEqual(gl.call_args.kwargs["limit_page_length"], overview.MAX_RETRY)


class TestUrlPreviewCache(unittest.TestCase):
	def test_url_previews_use_short_ttl(self):
		self.assertLessEqual(preview.URL_CACHE_SECONDS, 60)
		cache = MagicMock()
		cache.get_value.return_value = None
		with patch.object(preview.frappe, "cache", return_value=cache):
			preview._cached_text(
				"k", lambda: SimpleNamespace(text="hi", metadata={}), ttl=preview.URL_CACHE_SECONDS
			)
		self.assertEqual(cache.set_value.call_args.kwargs["expires_in_sec"], preview.URL_CACHE_SECONDS)
