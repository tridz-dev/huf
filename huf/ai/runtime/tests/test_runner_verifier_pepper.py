"""Runner verifier is stored pepper-wrapped (SEC-FIXES). Pure unit tests."""

import unittest

from huf.ai.runtime import runners as rn

P1, P2 = b"site-secret-one", b"site-secret-two"


class TestVerifierPepper(unittest.TestCase):
	def setUp(self):
		self.tid, self.secret, self.verifier = rn.new_token()

	def test_roundtrip(self):
		w = rn.wrap_verifier(self.verifier, self.tid, P1)
		self.assertTrue(w.startswith("p1:"))
		self.assertNotIn(self.verifier, w)
		self.assertEqual(rn.unwrap_verifier(w, self.tid, P1), self.verifier)

	def test_wrong_pepper_or_token_id_does_not_recover_key(self):
		w = rn.wrap_verifier(self.verifier, self.tid, P1)
		self.assertNotEqual(rn.unwrap_verifier(w, self.tid, P2), self.verifier)
		self.assertNotEqual(rn.unwrap_verifier(w, "hrt_other", P1), self.verifier)

	def test_db_leak_cannot_forge_signature(self):
		w = rn.wrap_verifier(self.verifier, self.tid, P1)
		forged = rn.sign_request(w, "POST", "/p", 1, "n")
		real = rn.sign_request(self.verifier, "POST", "/p", 1, "n")
		self.assertNotEqual(forged, real)

	def test_legacy_passthrough(self):
		self.assertEqual(rn.unwrap_verifier(self.verifier, self.tid, P1), self.verifier)
		self.assertEqual(rn.unwrap_verifier("", self.tid, P1), "")

	def test_client_signature_matches_unwrapped(self):
		w = rn.wrap_verifier(self.verifier, self.tid, P1)
		h = rn.client_headers(f"{self.tid}.{self.secret}", "POST", "/p", b"x", ts=5, nonce="abc")
		self.assertEqual(
			h[rn.HEADER_SIG],
			rn.sign_request(rn.unwrap_verifier(w, self.tid, P1), "POST", "/p", 5, "abc", b"x"),
		)
