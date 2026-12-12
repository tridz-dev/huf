"""L26: plain database/storage reasons, read-only Redis/pgvector probes, private-host guard for S3/SFTP,
fresh allowlist, and a non-zero query vector for Pinecone id listing."""

import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.knowledge.api import connection
from huf.ai.knowledge.library import allowlist, host_guard, readonly_probes
from huf.ai.knowledge.library import external_errors as ee
from huf.ai.knowledge.library.reasons import search_reason

PG = "(psycopg.OperationalError) connection failed: connection to server at \"127.0.0.1\", port 55432 failed: "
RAW = {
	"password": PG + "FATAL:  password authentication failed for user \"huf\"",
	"database": PG + "FATAL:  database \"nope\" does not exist",
	"user": PG + "FATAL:  role \"nobody\" does not exist",
	"down": PG + "Connection refused\n\tIs the server running on that host and accepting TCP/IP connections?",
	"ssl": PG + "server does not support SSL, but SSL was required",
}
PUBLIC = ("93.184.216.34",)
_THROW = None


def _throw(msg, exc=None, *_a, **_k):
	raise (exc or frappe.ValidationError)(msg)


def setUpModule():
	# frappe.throw needs a bound site to queue its message; the tests only need the exception.
	global _THROW
	_THROW = patch("frappe.throw", side_effect=_throw)
	_THROW.start()


def tearDownModule():
	_THROW.stop()


def _resolve(ips):
	return patch("huf.ai.outbound.ssrf.socket.getaddrinfo", return_value=[(2, 1, 6, "", (ip, 0)) for ip in ips])


class TestDatabaseReason(unittest.TestCase):
	def test_each_class_has_its_sentence(self):
		want = {
			"password": ee.DB_PASSWORD, "database": ee.DB_NAME_OR_USER, "user": ee.DB_NAME_OR_USER,
			"down": ee.DB_UNREACHABLE, "ssl": ee.DB_SECURE,
		}
		for key, reason in want.items():
			self.assertEqual(ee.database_reason(RAW[key]), reason, key)

	def test_unknown_text_is_not_mapped(self):
		self.assertIsNone(ee.database_reason("something odd"))

	def test_search_reason_uses_it_for_postgres_text_only(self):
		self.assertEqual(search_reason(RAW["password"]), ee.DB_PASSWORD)
		self.assertEqual(search_reason(RAW["down"]), ee.DB_UNREACHABLE)
		self.assertNotEqual(search_reason("401 authentication"), ee.DB_PASSWORD)


class TestPgvectorMessages(unittest.TestCase):
	def _backend(self, exc):
		from huf.ai.knowledge.backends import pgvector_backend as pb

		be = pb.PGVectorBackend()
		be.config = {"host": "127.0.0.1", "port": 1, "database": "d", "user": "u"}
		be._validate_config()
		eng = MagicMock()
		eng.begin.side_effect = exc
		return pb, be, eng

	def test_extension_error_is_plain(self):
		pb, be, eng = self._backend(Exception(RAW["down"]))
		with patch.object(pb, "create_engine", return_value=eng):
			with self.assertRaises(frappe.ValidationError) as cm:
				be._ensure_pgvector_extension()
		self.assertEqual(str(cm.exception), ee.DB_UNREACHABLE)
		self.assertNotIn("127.0.0.1", str(cm.exception))

	def test_unknown_extension_error_is_plain(self):
		pb, be, eng = self._backend(Exception("permission denied to create extension"))
		with patch.object(pb, "create_engine", return_value=eng):
			with self.assertRaises(frappe.ValidationError) as cm:
				be._ensure_pgvector_extension()
		self.assertEqual(str(cm.exception), ee.DB_EXTENSION)

	def test_test_connection_maps_pgvector_failure(self):
		def boom(_config):
			raise Exception(RAW["password"])  # noqa: TRY002

		values = {"knowledge_type": "pgvector", "pgvector_host": "db.example.com"}
		with (
			patch.object(connection.frappe, "has_permission", return_value=True),
			patch.object(connection.frappe, "conf", {}, create=True),
			_resolve(PUBLIC),
			patch.dict(connection.PROBES, {"pgvector": boom}),
		):
			out = connection.test_connection(values)
		self.assertEqual(out["message"], ee.DB_PASSWORD)


class TestReadonlyProbes(unittest.TestCase):
	def test_redis_probe_only_pings_and_lists(self):
		client = MagicMock()
		with patch("redis.Redis", return_value=client):
			ok, _msg = readonly_probes.probe_redis({"redis_host": "h", "redis_port": 6379})
		self.assertTrue(ok)
		client.ping.assert_called_once()
		client.execute_command.assert_called_once_with("FT._LIST")
		self.assertEqual({c[0] for c in client.method_calls}, {"ping", "execute_command", "close"})

	def test_redis_test_connection_never_builds_backend(self):
		client = MagicMock()
		with (
			patch.object(connection.frappe, "has_permission", return_value=True),
			patch.object(connection.frappe, "conf", {}, create=True),
			patch.object(connection.frappe, "get_roles", return_value=[]),
			_resolve(PUBLIC),
			patch("redis.Redis", return_value=client),
			patch.object(connection, "get_backend") as gb,
		):
			out = connection.test_connection(
				{"knowledge_type": "redis", "advanced_config": {"redis_host": "cache.example.com"}}
			)
		self.assertTrue(out["ok"], out)
		gb.assert_not_called()

	def _engine(self, found):
		executed = []
		conn = MagicMock()

		def run(stmt, *a, **k):
			executed.append(str(stmt))
			res = MagicMock()
			res.fetchone.return_value = (1,) if found else None
			return res

		conn.execute.side_effect = run
		engine = MagicMock()
		engine.connect.return_value.__enter__.return_value = conn
		return engine, executed

	def test_pgvector_probe_creates_nothing(self):
		engine, executed = self._engine(True)
		with patch("sqlalchemy.create_engine", return_value=engine):
			ok, _msg = readonly_probes.probe_pgvector({"host": "h", "port": 5432, "database": "d", "user": "u"})
		self.assertTrue(ok)
		self.assertEqual(len(executed), 2)
		self.assertTrue(all(s.strip().upper().startswith("SELECT") for s in executed), executed)
		engine.begin.assert_not_called()

	def test_pgvector_probe_reports_missing_extension(self):
		engine, _ = self._engine(False)
		with patch("sqlalchemy.create_engine", return_value=engine):
			ok, msg = readonly_probes.probe_pgvector({"host": "h", "database": "d", "user": "u"})
		self.assertFalse(ok)
		self.assertEqual(msg, ee.DB_EXTENSION)


class TestStorageReason(unittest.TestCase):
	def _client_error(self, code):
		from botocore.exceptions import ClientError

		return ClientError({"Error": {"Code": code, "Message": "raw text with bucket"}}, "ListObjectsV2")

	def test_s3_codes(self):
		self.assertEqual(ee.storage_reason(self._client_error("NoSuchBucket")), ee.STORAGE_BUCKET)
		for code in ("InvalidAccessKeyId", "SignatureDoesNotMatch", "AccessDenied"):
			self.assertEqual(ee.storage_reason(self._client_error(code)), ee.STORAGE_KEY)

	def test_closed_port_has_no_url(self):
		from botocore.exceptions import EndpointConnectionError

		exc = EndpointConnectionError(endpoint_url="http://127.0.0.1:59999/bucket?x=1")
		self.assertEqual(ee.storage_reason(exc), ee.STORAGE_UNREACHABLE)
		from huf.ai.knowledge.sources.scanners import scan_failure_reason

		self.assertNotIn("127.0.0.1", scan_failure_reason(exc))

	def test_sftp_login_and_blocked_host(self):
		import paramiko

		from huf.ai.knowledge.sources.scanners import scan_failure_reason

		self.assertEqual(ee.storage_reason(paramiko.AuthenticationException("x")), ee.STORAGE_LOGIN)
		self.assertEqual(scan_failure_reason(frappe.ValidationError("That host is not allowed.")), "That host is not allowed.")
		self.assertEqual(scan_failure_reason(ValueError("secret path /etc")), ee.STORAGE_OTHER)


class TestRunScanWiring(unittest.TestCase):
	def test_failed_scan_stores_plain_reason(self):
		from botocore.exceptions import EndpointConnectionError

		from huf.ai.knowledge.sources import scanners

		def boom(_ctx, _cfg):
			raise EndpointConnectionError(endpoint_url="http://127.0.0.1:59999/b")

		with (
			patch.object(scanners.frappe, "db", MagicMock(), create=True),
			patch.object(scanners.frappe, "flags", MagicMock(), create=True),
			patch.object(scanners, "load_limits", return_value=None),
			patch.object(scanners, "ScanContext", return_value=MagicMock()),
			patch.dict(scanners.SCANNERS, {"S3": boom}),
			patch.object(scanners.frappe, "log_error") as log_error,
			patch.object(scanners.frappe, "get_traceback", return_value="tb"),
			patch.object(scanners, "_fail_scan") as fail,
		):
			out = scanners.run_scan("ing", "S3", {})
		log_error.assert_called_once()
		self.assertEqual(out, {"status": "failed", "error": ee.STORAGE_UNREACHABLE})
		fail.assert_called_once_with("ing", ee.STORAGE_UNREACHABLE)


class TestHostGuard(unittest.TestCase):
	def _conf(self, hosts=()):
		return patch.object(connection.frappe, "conf", {"huf_knowledge_allowed_hosts": list(hosts)}, create=True)

	def test_private_host_refused_and_allowlisted_accepted(self):
		with self._conf(), _resolve(("127.0.0.1",)), patch.object(allowlist, "fresh_allowed_hosts", return_value=[]):
			with self.assertRaises(frappe.ValidationError) as cm:
				host_guard.ensure_host_allowed("http://localhost:9000")
		self.assertEqual(str(cm.exception), connection.BLOCKED)
		with self._conf(["localhost"]), _resolve(("127.0.0.1",)):
			host_guard.ensure_host_allowed("http://localhost:9000")

	def test_s3_client_with_private_endpoint_refused(self):
		from huf.ai.tools import s3

		creds = {"access_key_id": "a", "secret_access_key": "b", "endpoint_url": "http://localhost:9000"}
		with (
			patch.object(s3, "require_credential", side_effect=lambda _s, k: creds.get(k)),
			self._conf(),
			_resolve(("127.0.0.1",)),
			patch.object(allowlist, "fresh_allowed_hosts", return_value=[]),
		):
			with self.assertRaises(frappe.ValidationError):
				s3.get_s3_client()

	def test_s3_redirect_to_private_host_refused(self):
		from huf.ai.tools import s3

		creds = {"access_key_id": "a", "secret_access_key": "b", "endpoint_url": "https://store.example.com"}
		with (
			patch.object(s3, "require_credential", side_effect=lambda _s, k: creds.get(k)),
			self._conf(),
			_resolve(PUBLIC),
		):
			client = s3.get_s3_client()
		handlers = client.meta.events
		with self._conf(), _resolve(("169.254.169.254",)), patch.object(allowlist, "fresh_allowed_hosts", return_value=[]):
			with self.assertRaises(frappe.ValidationError):
				handlers.emit("before-send.s3", request=SimpleNamespace(url="http://metadata.internal/x"))

	def test_sftp_blocked_before_connect(self):
		from huf.ai.knowledge.sources import sftp_client

		doc = SimpleNamespace(enabled=1, host_key_fingerprint="fp", host="localhost", port=22)
		with (
			patch.object(sftp_client.frappe, "get_doc", return_value=doc),
			patch("huf.ai.tools.ssh_execution._connect_transport") as connect,
			self._conf(),
			_resolve(("127.0.0.1",)),
			patch.object(allowlist, "fresh_allowed_hosts", return_value=[]),
		):
			with self.assertRaises(frappe.ValidationError):
				sftp_client.open_sftp("conn")
		connect.assert_not_called()


class TestFreshAllowlist(unittest.TestCase):
	def test_reads_files_and_follows_changes(self):
		with tempfile.TemporaryDirectory() as tmp:
			site = os.path.join(tmp, "site_config.json")
			with open(site, "w") as fh:
				json.dump({allowlist.KEY: ["a.internal"]}, fh)
			allowlist._cache.clear()
			with (
				patch.object(allowlist.frappe, "get_site_path", return_value=site),
				patch.object(allowlist, "get_bench_path", return_value=tmp),
			):
				self.assertEqual(allowlist.fresh_allowed_hosts(), ["a.internal"])
				with open(site, "w") as fh:
					json.dump({allowlist.KEY: "b.internal c.internal"}, fh)
				os.utime(site, ns=(1, 2_000_000_000_000_000_000))
				self.assertEqual(allowlist.fresh_allowed_hosts(), ["b.internal", "c.internal"])

	def test_connection_uses_fresh_hosts_without_restart(self):
		with (
			patch.object(connection.frappe, "conf", {}, create=True),
			patch.object(connection, "fresh_allowed_hosts", return_value=["Db.Internal"]),
		):
			self.assertIn("db.internal", connection._allowed_hosts())


class TestPineconeListing(unittest.TestCase):
	def test_query_vector_is_not_zero(self):
		from huf.ai.knowledge.library.pinecone_listing import filtered_nodes

		index = MagicMock()
		index.query.return_value = SimpleNamespace(matches=[])
		store = SimpleNamespace(_pinecone_index=index, namespace="ns")
		with patch("llama_index.vector_stores.pinecone.base._to_pinecone_filter", return_value={}):
			filtered_nodes(store, MagicMock(), 10, 4)
		vec = index.query.call_args.kwargs["vector"]
		self.assertEqual(len(vec), 4)
		self.assertTrue(any(vec))

	def test_filtered_ids_returns_match_ids_with_non_zero_vector(self):
		from huf.ai.knowledge.library.pinecone_listing import filtered_ids

		index = MagicMock()
		index.query.return_value = SimpleNamespace(matches=[SimpleNamespace(id="v1"), SimpleNamespace(id="v2")])
		store = SimpleNamespace(_pinecone_index=index, namespace="ns")
		with patch("llama_index.vector_stores.pinecone.base._to_pinecone_filter", return_value={"k": 1}):
			self.assertEqual(filtered_ids(store, MagicMock(), 10, 4), ["v1", "v2"])
		kwargs = index.query.call_args.kwargs
		self.assertTrue(any(kwargs["vector"]))
		self.assertEqual((kwargs["namespace"], kwargs["filter"], kwargs["top_k"]), ("ns", {"k": 1}, 10))

	def test_backend_uses_listing_not_adapter_get_nodes(self):
		from huf.ai.knowledge.backends import pinecone_backend as pb

		be = pb.PineconeBackend()
		be._initialized = True
		be.dimension = 4
		be.knowledge_source = "ks"
		be.vector_store = MagicMock()
		with (
			patch.object(pb, "filtered_nodes", return_value=[]) as fn,
			patch.object(pb, "filtered_ids", return_value=[]) as fi,
			patch.object(pb.frappe, "local", SimpleNamespace(site="s"), create=True),
		):
			self.assertEqual(be.delete_chunks("i1"), 0)
			be.get_chunks("i1")
		self.assertEqual(fi.call_count, 1)
		self.assertEqual(fn.call_count, 1)
		be.vector_store.get_nodes.assert_not_called()


if __name__ == "__main__":
	unittest.main()
