"""Plugin manifest CLI.

bench --site X execute huf.ai.plugins.cli.validate --kwargs '{"path": "..."}'
python -m huf.ai.plugins.cli <path>
"""

from __future__ import annotations

import json
import sys

from huf.ai.plugins import manifest as mf


def validate(path: str, strict: bool = False) -> dict:
	"""Validate a manifest file/dir. Synthesised manifests yield warnings, not errors.

	strict: treat warnings as failure.
	"""
	try:
		data, synthesised = mf.load_or_synthesize(path)
	except (OSError, ValueError, KeyError) as e:  # json.JSONDecodeError is a ValueError
		return {"ok": False, "synthesised": False, "manifest": None,
			"issues": [mf._issue("error", "load_failed", "", str(e))]}
	huf_v = frappe_v = None
	try:
		import frappe

		import huf

		huf_v, frappe_v = huf.__version__, frappe.__version__
	except Exception:
		pass
	issues = mf.validate(data, running_huf_version=_norm(huf_v), running_frappe_version=_norm(frappe_v))
	if synthesised:
		issues.insert(0, mf._issue("warning", "synthesised", "", "no manifest found; synthesised from legacy layout"))
	failed = mf.has_errors(issues) or (strict and bool(issues))
	return {"ok": not failed, "synthesised": synthesised, "manifest": data, "issues": issues}


def _norm(v: str | None) -> str | None:
	"""'1.0.0-beta.10' stays; '15.3' -> '15.3.0'."""
	if not v:
		return None
	return v + ".0" if v.count(".") == 1 and v.replace(".", "").isdigit() else v


try:
	import frappe

	@frappe.whitelist()
	def validate_manifest(manifest: str | dict) -> dict:
		"""Validate a manifest JSON (string or dict) posted by a System Manager."""
		frappe.only_for("System Manager")
		data = json.loads(manifest) if isinstance(manifest, str) else manifest
		issues = mf.validate(data)
		return {"ok": not mf.has_errors(issues), "issues": issues}
except ImportError:  # pragma: no cover - plain-python usage
	pass


def sign(package_dir: str, key_file: str, publisher_id: str) -> dict:
	"""Sign ``package_dir/huf-plugin.json`` in place (Ed25519). Returns the signed manifest."""
	from huf.ai.plugins.signing import _cli_sign

	return _cli_sign(package_dir, key_file, publisher_id)


def main(argv: list[str] | None = None) -> int:
	args = list(argv if argv is not None else sys.argv[1:])
	if args and args[0] == "sign":
		if len(args) != 4:
			print("usage: python -m huf.ai.plugins.cli sign <package_dir> <key_file> <publisher_id>", file=sys.stderr)
			return 2
		sign(*args[1:])
		print(f"signed {args[1]} as {args[3]}")
		return 0
	strict = "--strict" in args
	args = [a for a in args if a != "--strict"]
	if len(args) != 1:
		print("usage: python -m huf.ai.plugins.cli <path> [--strict]", file=sys.stderr)
		return 2
	res = validate(args[0], strict=strict)
	print(json.dumps(res, indent=2))
	return 0 if res["ok"] else 1


if __name__ == "__main__":
	sys.exit(main())
