"""Ed25519 package signing and verification for HUF plugins.

Pure Python (no Frappe import at module level) so it runs in CI and in plain
interpreters. Only public keys ever leave the signer; private keys are passed
in by the signing CLI and never stored on a site.

Canonical digest: sha256 over a stream of ``path NUL length NUL bytes`` records,
sorted by POSIX path, where the manifest is included as ``huf-plugin.json`` with
its ``signature`` key removed and serialised with sorted keys and compact
separators. Identical content therefore always yields an identical digest.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
from collections.abc import Callable, Mapping
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

MANIFEST_NAME = "huf-plugin.json"
SIGNATURE_ALGORITHM = "ed25519"
INSTALL_MODES = ("require_signed", "warn_unsigned", "allow_unsigned")
DEFAULT_INSTALL_MODE = "warn_unsigned"

# Core-published plugins are signed by a key shipped in the app. Empty until the
# release key is provisioned; an empty map means no core key is trusted.
CORE_PUBLISHER_ID = "huf.core"
CORE_PUBLIC_KEYS: dict[str, str] = {}

# Verdicts
VERDICT_VALID = "valid"
VERDICT_UNSIGNED = "unsigned"
VERDICT_INVALID = "invalid"

# Install decisions
DECISION_ALLOW = "allow"
DECISION_WARN = "warn"  # installable only with explicit approval, never auto-installed
DECISION_REJECT = "reject"


def _b64decode(value: str) -> bytes | None:
	if not isinstance(value, str):
		return None
	try:
		return base64.b64decode(value.strip(), validate=True)
	except (binascii.Error, ValueError):
		return None


def _strip_signature(manifest: Mapping[str, Any]) -> dict[str, Any]:
	return {k: v for k, v in manifest.items() if k != "signature"}


def manifest_bytes(manifest: Mapping[str, Any]) -> bytes:
	"""Canonical bytes of a manifest with its signature block removed."""
	return json.dumps(
		_strip_signature(manifest), sort_keys=True, separators=(",", ":"), ensure_ascii=False
	).encode("utf-8")


def _normalise_path(path: str) -> str:
	norm = path.replace(os.sep, "/")
	if not norm or norm.startswith("/") or any(seg in ("", ".", "..") for seg in norm.split("/")):
		raise ValueError(f"unsafe package path: {path!r}")
	return norm


def canonical_digest(files: Mapping[str, bytes], manifest: Mapping[str, Any]) -> str:
	"""Return the hex sha256 digest over all package files plus the manifest.

	``files`` maps relative POSIX paths to raw bytes. The manifest is included
	under :data:`MANIFEST_NAME`, and any ``files`` entry with that name is
	ignored so the digest cannot be made to cover two different manifests.
	"""
	entries: dict[str, bytes] = {}
	for path, content in files.items():
		norm = _normalise_path(path)
		if norm == MANIFEST_NAME:
			continue
		if not isinstance(content, bytes | bytearray):
			raise TypeError(f"content for {norm!r} must be bytes")
		entries[norm] = bytes(content)
	entries[MANIFEST_NAME] = manifest_bytes(manifest)

	digest = hashlib.sha256()
	for path in sorted(entries):
		body = entries[path]
		digest.update(path.encode("utf-8") + b"\0" + str(len(body)).encode("ascii") + b"\0")
		digest.update(body)
	return digest.hexdigest()


def read_package_files(root: str) -> dict[str, bytes]:
	"""Read every regular file under ``root`` into a path -> bytes mapping."""
	out: dict[str, bytes] = {}
	for dirpath, _dirnames, filenames in os.walk(root):
		for name in filenames:
			full = os.path.join(dirpath, name)
			if os.path.islink(full):
				raise ValueError(f"symlinks are not allowed in signed packages: {full}")
			rel = os.path.relpath(full, root).replace(os.sep, "/")
			with open(full, "rb") as fh:
				out[rel] = fh.read()
	return out


def generate_keypair() -> tuple[str, str]:
	"""Return ``(private_b64, public_b64)`` raw Ed25519 keys for the signing CLI."""
	private = Ed25519PrivateKey.generate()
	priv_raw = private.private_bytes(
		serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
	)
	pub_raw = private.public_key().public_bytes(
		serialization.Encoding.Raw, serialization.PublicFormat.Raw
	)
	return base64.b64encode(priv_raw).decode("ascii"), base64.b64encode(pub_raw).decode("ascii")


def public_key_from_b64(value: str) -> Ed25519PublicKey | None:
	"""Parse a base64 raw 32-byte Ed25519 public key. None when malformed."""
	raw = _b64decode(value)
	if raw is None or len(raw) != 32:
		return None
	try:
		return Ed25519PublicKey.from_public_bytes(raw)
	except ValueError:
		return None


def signed_message(publisher_id: str, digest_hex: str) -> bytes:
	"""Bytes covered by the signature. The publisher id is bound in, so a signature
	cannot be re-attributed to another publisher."""
	return f"{publisher_id}\n{digest_hex}".encode()


def sign_digest(publisher_id: str, digest_hex: str, private_b64: str) -> str:
	"""Sign the publisher-bound digest and return the base64 signature."""
	raw = _b64decode(private_b64)
	if raw is None or len(raw) != 32:
		raise ValueError("private key must be a base64 raw 32-byte Ed25519 seed")
	sig = Ed25519PrivateKey.from_private_bytes(raw).sign(signed_message(publisher_id, digest_hex))
	return base64.b64encode(sig).decode("ascii")


def sign_manifest(files: Mapping[str, bytes], manifest: dict[str, Any], private_b64: str,
		publisher_id: str) -> dict[str, Any]:
	"""Return a copy of ``manifest`` carrying a signature block."""
	digest = canonical_digest(files, manifest)
	signed = dict(_strip_signature(manifest))
	signed["signature"] = {
		"algorithm": SIGNATURE_ALGORITHM,
		"publisher": publisher_id,
		"digest": digest,
		"value": sign_digest(publisher_id, digest, private_b64),
	}
	return signed


def verify_manifest(files: Mapping[str, bytes], manifest: Mapping[str, Any],
		key_lookup: Callable[[str], str | None]) -> dict[str, Any]:
	"""Verify package integrity and publisher identity.

	``key_lookup(publisher_id)`` returns the base64 public key for an *active*
	publisher, or None when the publisher is unknown or revoked. Returns a dict
	with ``verdict`` (valid | unsigned | invalid), ``publisher`` and ``reason``.
	"""
	block = manifest.get("signature")
	if block is None:
		return {"verdict": VERDICT_UNSIGNED, "publisher": None, "reason": "no signature block"}
	if not isinstance(block, Mapping):
		return {"verdict": VERDICT_INVALID, "publisher": None, "reason": "signature must be an object"}

	publisher = block.get("publisher")
	if block.get("algorithm") != SIGNATURE_ALGORITHM or not isinstance(publisher, str) or not publisher:
		return {"verdict": VERDICT_INVALID, "publisher": publisher, "reason": "unsupported signature block"}

	try:
		digest = canonical_digest(files, manifest)
	except (TypeError, ValueError) as exc:
		return {"verdict": VERDICT_INVALID, "publisher": publisher, "reason": str(exc)}

	if block.get("digest") != digest:
		return {"verdict": VERDICT_INVALID, "publisher": publisher, "reason": "digest mismatch (tampered)"}

	key_b64 = key_lookup(publisher)
	if not key_b64:
		return {"verdict": VERDICT_INVALID, "publisher": publisher, "reason": "publisher not trusted or revoked"}
	pub = public_key_from_b64(key_b64)
	sig = _b64decode(block.get("value", ""))
	if pub is None or sig is None:
		return {"verdict": VERDICT_INVALID, "publisher": publisher, "reason": "malformed key or signature"}
	try:
		pub.verify(sig, signed_message(publisher, digest))
	except InvalidSignature:
		return {"verdict": VERDICT_INVALID, "publisher": publisher, "reason": "signature does not verify"}
	return {"verdict": VERDICT_VALID, "publisher": publisher, "reason": "ok"}


def core_key_lookup(publisher_id: str) -> str | None:
	"""Key lookup for core-published packages only."""
	return CORE_PUBLIC_KEYS.get(publisher_id)


def install_decision(verdict: str, mode: str = DEFAULT_INSTALL_MODE) -> str:
	"""Map a verification verdict and Huf Settings install mode to a decision.

	Invalid or tampered packages are always rejected. Unsigned packages are
	rejected in ``require_signed``, and otherwise may only be installed with
	explicit approval (never auto-installed).
	"""
	if mode not in INSTALL_MODES:
		raise ValueError(f"unknown install mode: {mode!r}")
	if verdict == VERDICT_VALID:
		return DECISION_ALLOW
	if verdict == VERDICT_UNSIGNED:
		if mode == "require_signed":
			return DECISION_REJECT
		if mode == "allow_unsigned":
			return DECISION_ALLOW
		return DECISION_WARN
	return DECISION_REJECT


def _cli_sign(package_dir: str, key_file: str, publisher_id: str) -> dict[str, Any]:
	"""Sign ``package_dir/huf-plugin.json`` in place and return the signed manifest."""
	with open(os.path.join(package_dir, MANIFEST_NAME), encoding="utf-8") as fh:
		manifest = json.load(fh)
	with open(key_file, encoding="utf-8") as fh:
		private_b64 = fh.read().strip()
	files = read_package_files(package_dir)
	files.pop(MANIFEST_NAME, None)
	signed = sign_manifest(files, manifest, private_b64, publisher_id)
	with open(os.path.join(package_dir, MANIFEST_NAME), "w", encoding="utf-8") as fh:
		json.dump(signed, fh, indent=2, ensure_ascii=False)
		fh.write("\n")
	return signed


def main(argv: list[str] | None = None) -> int:
	"""CLI: ``keygen OUT_PREFIX`` writes ``OUT_PREFIX.key`` (private, 0600) and ``.pub``;
	``sign PACKAGE_DIR KEY_FILE PUBLISHER_ID`` signs the package manifest in place."""
	import sys

	args = list(argv if argv is not None else sys.argv[1:])
	if len(args) == 2 and args[0] == "keygen":
		priv, pub = generate_keypair()
		fd = os.open(args[1] + ".key", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
		with os.fdopen(fd, "w", encoding="utf-8") as fh:
			fh.write(priv + "\n")
		with open(args[1] + ".pub", "w", encoding="utf-8") as fh:
			fh.write(pub + "\n")
		print(f"wrote {args[1]}.key (keep secret) and {args[1]}.pub")
		return 0
	if len(args) == 4 and args[0] == "sign":
		_cli_sign(args[1], args[2], args[3])
		print(f"signed {args[1]} as {args[3]}")
		return 0
	print("usage: python -m huf.ai.plugins.signing keygen OUT_PREFIX | sign PACKAGE_DIR KEY_FILE PUBLISHER_ID",
		file=sys.stderr)
	return 2


if __name__ == "__main__":
	raise SystemExit(main())
