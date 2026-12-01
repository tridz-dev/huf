import base64
import json
import os
import stat
import tempfile
import unittest

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from huf.ai.plugins import signing as sg

PUB_ID = "com.acme"


def _keypair():
	priv_b64, pub_b64 = sg.generate_keypair()
	return priv_b64, pub_b64


def _manifest(**kw):
	m = {"manifest_version": 1, "id": "com.acme.crm", "type": "skill", "name": "CRM", "version": "1.0.0"}
	m.update(kw)
	return m


FILES = {"skill.md": b"# hi\n", "lib/tool.py": b"print(1)\n"}


def _lookup(pub_b64):
	return lambda pid: pub_b64 if pid == PUB_ID else None


class TestCanonicalDigest(unittest.TestCase):
	def test_stable_across_key_order_and_file_order(self):
		a = sg.canonical_digest(dict(FILES), {"id": "x", "version": "1"})
		b = sg.canonical_digest(dict(reversed(list(FILES.items()))), {"version": "1", "id": "x"})
		self.assertEqual(a, b)

	def test_signature_block_excluded_from_digest(self):
		base = _manifest()
		with_sig = dict(base, signature={"value": "junk"})
		self.assertEqual(sg.canonical_digest(FILES, base), sg.canonical_digest(FILES, with_sig))

	def test_manifest_file_in_files_map_ignored(self):
		m = _manifest()
		d1 = sg.canonical_digest(FILES, m)
		d2 = sg.canonical_digest(dict(FILES, **{"huf-plugin.json": b"{}"}), m)
		self.assertEqual(d1, d2)

	def test_length_prefix_prevents_concatenation_collision(self):
		d1 = sg.canonical_digest({"a": b"bc"}, {})
		d2 = sg.canonical_digest({"ab": b"c"}, {})
		self.assertNotEqual(d1, d2)

	def test_rejects_unsafe_paths(self):
		for bad in ("../escape.py", "/abs.py"):
			with self.assertRaises(ValueError):
				sg.canonical_digest({bad: b"x"}, {})

	def test_rejects_non_bytes_content(self):
		with self.assertRaises(TypeError):
			sg.canonical_digest({"a.py": "text"}, {})


class TestSignVerify(unittest.TestCase):
	def setUp(self):
		self.priv, self.pub = _keypair()

	def _signed(self, files=FILES, manifest=None):
		return sg.sign_manifest(files, manifest or _manifest(), self.priv, PUB_ID)

	def test_valid_roundtrip(self):
		m = self._signed()
		res = sg.verify_manifest(FILES, m, _lookup(self.pub))
		self.assertEqual(res["verdict"], sg.VERDICT_VALID)
		self.assertEqual(res["publisher"], PUB_ID)

	def test_unsigned_manifest(self):
		res = sg.verify_manifest(FILES, _manifest(), _lookup(self.pub))
		self.assertEqual(res["verdict"], sg.VERDICT_UNSIGNED)

	def test_tampered_file_is_invalid(self):
		m = self._signed()
		tampered = dict(FILES, **{"skill.md": b"# evil\n"})
		res = sg.verify_manifest(tampered, m, _lookup(self.pub))
		self.assertEqual(res["verdict"], sg.VERDICT_INVALID)
		self.assertIn("digest mismatch", res["reason"])

	def test_tampered_manifest_is_invalid(self):
		m = self._signed()
		m["version"] = "9.9.9"
		res = sg.verify_manifest(FILES, m, _lookup(self.pub))
		self.assertEqual(res["verdict"], sg.VERDICT_INVALID)

	def test_wrong_key_is_invalid(self):
		m = self._signed()
		_, other_pub = _keypair()
		res = sg.verify_manifest(FILES, m, _lookup(other_pub))
		self.assertEqual(res["verdict"], sg.VERDICT_INVALID)
		self.assertIn("does not verify", res["reason"])

	def test_forged_digest_with_wrong_signature_is_invalid(self):
		m = self._signed()
		m["signature"]["value"] = base64.b64encode(b"\x00" * 64).decode()
		res = sg.verify_manifest(FILES, m, _lookup(self.pub))
		self.assertEqual(res["verdict"], sg.VERDICT_INVALID)

	def test_revoked_or_unknown_publisher_is_invalid(self):
		m = self._signed()
		res = sg.verify_manifest(FILES, m, lambda pid: None)
		self.assertEqual(res["verdict"], sg.VERDICT_INVALID)
		self.assertIn("not trusted", res["reason"])

	def test_publisher_key_swap_detected(self):
		# Signature by publisher A must not verify when claimed as publisher B
		m = self._signed()
		m["signature"]["publisher"] = "com.other"
		res = sg.verify_manifest(FILES, m, lambda pid: self.pub)
		self.assertEqual(res["verdict"], sg.VERDICT_INVALID)

	def test_malformed_signature_block_shapes(self):
		cases = [
			"not-a-dict",
			{"algorithm": "rsa", "publisher": PUB_ID, "value": "x", "digest": "y"},
			{"algorithm": "ed25519", "publisher": "", "value": "x", "digest": "y"},
		]
		for block in cases:
			res = sg.verify_manifest(FILES, _manifest(signature=block), _lookup(self.pub))
			self.assertEqual(res["verdict"], sg.VERDICT_INVALID, block)

	def test_signature_not_portable_across_publishers(self):
		other_priv, other_pub = _keypair()
		m = sg.sign_manifest(FILES, _manifest(), other_priv, "com.other")
		# Same key registered under the claimed id still must not verify if the id differs
		res = sg.verify_manifest(FILES, m, lambda pid: other_pub if pid == "com.acme" else None)
		self.assertEqual(res["verdict"], sg.VERDICT_INVALID)

	def test_malformed_key_material(self):
		m = self._signed()
		res = sg.verify_manifest(FILES, m, lambda pid: "AAAA")
		self.assertEqual(res["verdict"], sg.VERDICT_INVALID)

	def test_bad_private_key_rejected_at_sign_time(self):
		with self.assertRaises(ValueError):
			sg.sign_manifest(FILES, _manifest(), "bm90LWEta2V5", PUB_ID)

	def test_public_key_parsing(self):
		self.assertIsNotNone(sg.public_key_from_b64(self.pub))
		self.assertIsNone(sg.public_key_from_b64(base64.b64encode(b"short").decode()))
		self.assertIsNone(sg.public_key_from_b64("!!!not base64!!!"))
		self.assertIsNone(sg.public_key_from_b64(None))

	def test_keypair_is_raw_32_bytes(self):
		self.assertEqual(len(base64.b64decode(self.priv)), 32)
		self.assertEqual(len(base64.b64decode(self.pub)), 32)

	def test_signing_matches_cryptography_reference(self):
		seed = base64.b64decode(self.priv)
		ref = Ed25519PrivateKey.from_private_bytes(seed)
		digest = sg.canonical_digest(FILES, _manifest())
		sig = base64.b64decode(sg.sign_digest(PUB_ID, digest, self.priv))
		ref.public_key().verify(sig, sg.signed_message(PUB_ID, digest))  # raises if wrong


class TestInstallDecision(unittest.TestCase):
	def test_valid_always_allowed(self):
		for mode in sg.INSTALL_MODES:
			self.assertEqual(sg.install_decision(sg.VERDICT_VALID, mode), sg.DECISION_ALLOW)

	def test_invalid_always_rejected(self):
		for mode in sg.INSTALL_MODES:
			self.assertEqual(sg.install_decision(sg.VERDICT_INVALID, mode), sg.DECISION_REJECT)

	def test_unsigned_per_mode(self):
		self.assertEqual(sg.install_decision(sg.VERDICT_UNSIGNED, "require_signed"), sg.DECISION_REJECT)
		self.assertEqual(sg.install_decision(sg.VERDICT_UNSIGNED, "warn_unsigned"), sg.DECISION_WARN)
		self.assertEqual(sg.install_decision(sg.VERDICT_UNSIGNED, "allow_unsigned"), sg.DECISION_ALLOW)

	def test_default_mode_is_warn_unsigned(self):
		self.assertEqual(sg.DEFAULT_INSTALL_MODE, "warn_unsigned")
		self.assertEqual(sg.install_decision(sg.VERDICT_UNSIGNED), sg.DECISION_WARN)

	def test_unknown_mode_raises(self):
		with self.assertRaises(ValueError):
			sg.install_decision(sg.VERDICT_VALID, "yolo")


class TestPackageIO(unittest.TestCase):
	def test_read_package_files_and_sign_cli_roundtrip(self):
		with tempfile.TemporaryDirectory() as tmp:
			pkg = os.path.join(tmp, "pkg")
			os.makedirs(os.path.join(pkg, "lib"))
			with open(os.path.join(pkg, "skill.md"), "wb") as fh:
				fh.write(b"hello")
			with open(os.path.join(pkg, "lib", "t.py"), "wb") as fh:
				fh.write(b"x=1")
			with open(os.path.join(pkg, "huf-plugin.json"), "w") as fh:
				json.dump(_manifest(), fh)
			prefix = os.path.join(tmp, "k")
			self.assertEqual(sg.main(["keygen", prefix]), 0)
			mode = stat.S_IMODE(os.stat(prefix + ".key").st_mode)
			self.assertEqual(mode, 0o600)
			with open(prefix + ".pub") as fh:
				pub = fh.read().strip()
			self.assertEqual(sg.main(["sign", pkg, prefix + ".key", PUB_ID]), 0)
			with open(os.path.join(pkg, "huf-plugin.json")) as fh:
				signed = json.load(fh)
			files = sg.read_package_files(pkg)
			files.pop("huf-plugin.json")
			self.assertEqual(sg.verify_manifest(files, signed, _lookup(pub))["verdict"], sg.VERDICT_VALID)
			# Tamper on disk
			with open(os.path.join(pkg, "skill.md"), "wb") as fh:
				fh.write(b"changed")
			files = sg.read_package_files(pkg)
			files.pop("huf-plugin.json")
			self.assertEqual(sg.verify_manifest(files, signed, _lookup(pub))["verdict"], sg.VERDICT_INVALID)

	def test_symlink_rejected(self):
		with tempfile.TemporaryDirectory() as tmp:
			target = os.path.join(tmp, "real.txt")
			with open(target, "w") as fh:
				fh.write("x")
			os.symlink(target, os.path.join(tmp, "link.txt"))
			with self.assertRaises(ValueError):
				sg.read_package_files(tmp)

	def test_cli_usage_error(self):
		self.assertEqual(sg.main(["bogus"]), 2)

	def test_core_lookup_empty_by_default(self):
		self.assertIsNone(sg.core_key_lookup(sg.CORE_PUBLISHER_ID))


if __name__ == "__main__":
	unittest.main()


class TestPathAmbiguity(unittest.TestCase):
	def test_ambiguous_paths_rejected(self):
		for bad in ("a//b", "./a", "a/./b", "/abs", "../x", ""):
			with self.assertRaises(ValueError):
				sg.canonical_digest({bad: b"x"}, {"id": "x"})

	def test_cli_sign_entrypoint(self):
		from huf.ai.plugins import cli

		self.assertTrue(callable(cli.sign))
