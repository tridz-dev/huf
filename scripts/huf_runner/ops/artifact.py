"""Artifact sync: workspace file <-> inline base64 payload with a sha256 integrity check."""

from __future__ import annotations

import base64
import binascii
import hashlib

from .schema import MAX_ARTIFACT_BYTES, OpError


def upload(ex, params):
	f = ex.ws.resolve(params.get("path"))
	if not f.is_file():
		raise OpError("not_a_file", "not a file")
	if f.stat().st_size > MAX_ARTIFACT_BYTES:
		raise OpError("too_large", f"artifact exceeds {MAX_ARTIFACT_BYTES} bytes")
	data = f.read_bytes()
	return {
		"path": ex.ws.rel(f),
		"size": len(data),
		"sha256": hashlib.sha256(data).hexdigest(),
		"data_b64": base64.b64encode(data).decode(),
	}


def download(ex, params):
	b64, want = params.get("data_b64"), params.get("sha256")
	if not isinstance(b64, str) or not isinstance(want, str):
		raise OpError("invalid_params", "data_b64 and sha256 required")
	if len(b64) > MAX_ARTIFACT_BYTES * 4 // 3 + 8:
		raise OpError("too_large", f"artifact exceeds {MAX_ARTIFACT_BYTES} bytes")
	try:
		data = base64.b64decode(b64, validate=True)
	except (binascii.Error, ValueError):
		raise OpError("invalid_params", "data_b64 is not valid base64") from None
	if hashlib.sha256(data).hexdigest() != want.lower():
		raise OpError("hash_mismatch", "sha256 does not match the payload")
	f = ex.ws.resolve(params.get("path"), must_exist=False)
	if f.is_dir():
		raise OpError("is_a_directory", "path is a directory")
	f.parent.mkdir(parents=True, exist_ok=True)
	ex.ws.resolve(ex.ws.rel(f.parent))
	f.write_bytes(data)
	return {"path": ex.ws.rel(f), "size": len(data), "sha256": want.lower()}
