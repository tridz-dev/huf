from __future__ import annotations

import os
import shlex
import subprocess

from .schema import DEFAULT_EXEC_TIMEOUT_S, MAX_EXEC_TIMEOUT_S, MAX_OUTPUT_BYTES, OpError

SAFE_ENV = ("PATH", "LANG", "LC_ALL", "TZ")


def run(ex, params):
	"""Run one program (no shell: metacharacters are not interpreted) with cwd confined to the workspace."""
	cmd = params.get("command")
	argv = params.get("argv")
	if argv is None:
		if not isinstance(cmd, str) or not cmd.strip():
			raise OpError("invalid_params", "command (string) or argv (list) required")
		try:
			argv = shlex.split(cmd)
		except ValueError as exc:
			raise OpError("invalid_params", f"bad command: {exc}") from None
	if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
		raise OpError("invalid_params", "argv must be a non-empty list of strings")
	cwd = ex.ws.resolve(params.get("cwd") or ".")
	if not cwd.is_dir():
		raise OpError("not_a_directory", "cwd is not a directory")
	try:
		timeout = float(params.get("timeout_s") or DEFAULT_EXEC_TIMEOUT_S)
	except (TypeError, ValueError):
		raise OpError("invalid_params", "timeout_s must be a number") from None
	timeout = max(1.0, min(timeout, MAX_EXEC_TIMEOUT_S))
	env = {k: os.environ[k] for k in SAFE_ENV if k in os.environ}
	env["HOME"] = str(ex.ws.root)
	try:
		proc = subprocess.run(  # noqa: S603
			argv, cwd=cwd, env=env, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL
		)
	except FileNotFoundError:
		raise OpError("not_found", f"program not found: {argv[0]}") from None
	except subprocess.TimeoutExpired:
		raise OpError("timeout", f"command exceeded {timeout:g}s") from None

	def cut(b: bytes):
		return b[:MAX_OUTPUT_BYTES].decode("utf-8", "replace"), len(b) > MAX_OUTPUT_BYTES

	out, t1 = cut(proc.stdout)
	err, t2 = cut(proc.stderr)
	return {"exit_code": proc.returncode, "stdout": out, "stderr": err, "truncated": t1 or t2}
