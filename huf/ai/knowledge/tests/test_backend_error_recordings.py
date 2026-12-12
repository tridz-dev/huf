"""Recorded backend error payloads (Couchbase, Qdrant, Elasticsearch, Pinecone, Weaviate) through the reason mappers.

Backend specific only; the generic reason table lives in test_reasons_table.
"""

import unittest

from huf.ai.knowledge.backends.couchbase_backend.config import CouchbaseSettings
from huf.ai.knowledge.library import reasons as r

SECRET = "s3kr1t-PASSWORD-xyz"  # noqa: S105
SECRETS = (SECRET, "10.0.0.7", "sk-live-abc123")


class TestCouchbaseRecordings(unittest.TestCase):
	def test_similarity_rejected_on_old_server(self):
		raw = (
			"Couchbase connection failed: InternalServerFailureException: status 400 "
			"rest_create_index: error creating index, err: invalid similarity metric 'cosine'"
		)
		self.assertEqual(r.friendly_reason(raw, source=True), r.BACKEND_COUCHBASE_SIMILARITY)

	def test_other_index_failure_is_masked_generic(self):
		for raw in (
			"Couchbase connection failed: rest_create_index: err: vector typed fields are not supported (Community Edition)",
			"Couchbase connection failed: unknown error at 10.0.0.7:8094",
			"Couchbase connection failed: index creation failed: bucket quota",
		):
			with self.subTest(raw=raw):
				out = r.friendly_reason(raw, source=True)
				self.assertNotIn("10.0.0.7", out)
				self.assertNotIn("file type", out)

	def test_connection_failures_keep_their_own_sentence(self):
		out = r.friendly_reason("Couchbase connection failed: unambiguous timeout at 10.0.0.7", source=True)
		self.assertNotEqual(out, r.BACKEND_COUCHBASE_SIMILARITY)
		self.assertNotIn("10.0.0.7", out)
		self.assertNotIn("file type", out)

	def test_stored_reason_is_idempotent(self):
		for reason in r.BACKEND_REASONS:
			self.assertEqual(r.friendly_reason(reason, source=True), reason)

	def test_password_masked_in_wrapped_error(self):
		s = CouchbaseSettings(
			connection_string="couchbases://h", username="u", bucket="b", scope="_default", collection="c",
			index_name="i", dimension=8, timeout_s=5, password=SECRET,
		) if "password" in CouchbaseSettings.__dataclass_fields__ else None
		self.assertIsNotNone(s)
		self.assertNotIn(SECRET, s.mask(f"auth failed for u:{SECRET}@h"))
		self.assertEqual(s.mask("no secret here"), "no secret here")


class TestSearchRecordings(unittest.TestCase):
	CASES = {  # noqa: RUF012
		"qdrant 401": ("UnexpectedResponse: Unexpected Response: 401 (Unauthorized) api-key=sk-live-abc123", r.SEARCH_AUTH),
		"qdrant refused": ("ResponseHandlingException: [Errno 111] Connection refused", r.SEARCH_UNREACHABLE),
		"qdrant dim": ("Wrong input: Vector dimension error: expected dim: 768, got 3072", r.DIMENSION_MISMATCH),
		"es 401": ("AuthenticationException(401, 'security_exception', 'missing authentication credentials')", r.SEARCH_AUTH),
		"es 404": ("NotFoundError(404, 'index_not_found_exception', 'no such index [huf_x]')", r.SEARCH_NOT_FOUND),
		"es refused": ("ConnectionError: Connection refused by 10.0.0.7:9200", r.SEARCH_UNREACHABLE),
		"es 429": ("ApiError(429, 'es_rejected_execution_exception')", r.SEARCH_BUSY),
		"pinecone 401": ("UnauthorizedException: (401) Reason: Unauthorized API key sk-live-abc123", r.SEARCH_AUTH),
		"pinecone 404": ("NotFoundException: (404) Reason: Not Found index huf", r.SEARCH_NOT_FOUND),
		"weaviate grpc": ("WeaviateGRPCUnavailableError: gRPC health check failed at 10.0.0.7:50051", r.SEARCH_UNREACHABLE),
	}

	def test_recordings_map_to_expected_reason(self):
		for name, (raw, want) in self.CASES.items():
			with self.subTest(name):
				self.assertEqual(r.search_reason(raw), want)

	def test_no_reason_echoes_raw_detail(self):
		for name, (raw, _want) in self.CASES.items():
			with self.subTest(name):
				out = r.search_reason(raw)
				for secret in SECRETS:
					self.assertNotIn(secret, out)
				self.assertIn(out, r.SEARCH_REASONS)

	def test_exception_objects_work_like_text(self):
		self.assertEqual(r.search_reason(ConnectionRefusedError("boom")), r.SEARCH_UNREACHABLE)
		self.assertEqual(r.search_reason(RuntimeError("something odd")), r.SEARCH_FAILED)

	def test_source_failures_are_never_shown_as_unsupported_file(self):
		for name, (raw, _want) in self.CASES.items():
			with self.subTest(name):
				self.assertNotIn("file type", r.friendly_reason(raw, source=True).lower())


if __name__ == "__main__":
	unittest.main()
