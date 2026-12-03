"""SSH transport, remote process-group kill and result type for ``huf.ai.tools.ssh_execution``."""

from __future__ import annotations

import base64
import hashlib
import io
import select
import socket
import time
from dataclasses import dataclass

import frappe
import paramiko

DEFAULT_CONNECTION_TIMEOUT_S = 10
DEFAULT_EXECUTION_TIMEOUT_S = 300
DEFAULT_IDLE_TIMEOUT_S = 30
DEFAULT_STDOUT_MAX_BYTES = 65536
DEFAULT_STDERR_MAX_BYTES = 65536
DEFAULT_COMBINED_OUTPUT_MAX_BYTES = 131072
DEFAULT_MAX_CONCURRENT_COMMANDS = 1


@dataclass
class SSHExecutionResult:
	stdout: str
	stderr: str
	exit_code: int | None
	exit_status: str
	wall_s: float
	output_bytes: int
	limits_hit: bool
	host_key_fingerprint: str
	host_key_type: str
	timed_out: bool = False
	idle_timed_out: bool = False
	#: Remote process-group termination (T01-PR11): None = not needed/attempted.
	remote_kill: dict | None = None


_PGID_MARKER = "HUF_PGID:"
REMOTE_KILL_GRACE_S = 2


def _wrap_with_pgid(command: str) -> str:
	"""Announce the remote shell's process group (== its pid: sshd gives each exec its own session)."""
	return f'echo "{_PGID_MARKER}$$" >&2; {command}'


def _extract_pgid(stderr: bytearray) -> tuple[int | None, bytearray]:
	"""Strip the leading marker line from stderr; return ``(pgid, remaining stderr)``."""
	marker = _PGID_MARKER.encode()
	if not stderr.startswith(marker):
		return None, stderr
	nl = stderr.find(b"\n")
	if nl < 0:
		return None, stderr
	digits = bytes(stderr[len(marker) : nl]).strip()
	if not digits.isdigit():
		return None, stderr
	return int(digits), bytearray(stderr[nl + 1 :])


def _remote_oneshot(transport, command: str, timeout: int = 5) -> tuple[int | None, str]:
	channel = transport.open_session(timeout=timeout)
	channel.exec_command(command)
	deadline = time.monotonic() + timeout
	out = bytearray()
	while time.monotonic() < deadline:
		while channel.recv_ready():
			out.extend(channel.recv(4096))
		if channel.exit_status_ready():
			while channel.recv_ready():
				out.extend(channel.recv(4096))
			break
		time.sleep(0.05)
	rc = channel.recv_exit_status() if channel.exit_status_ready() else None
	try:
		channel.close()
	except Exception:  # noqa: BLE001
		pass
	return rc, out.decode("utf-8", errors="replace")


def terminate_remote_group(transport, pgid: int, grace_s: float = REMOTE_KILL_GRACE_S) -> dict:
	"""TERM, then KILL, the remote process group; verify none survive (``kill -0``)."""
	pgid = int(pgid)
	if pgid <= 1:
		return {"pgid": pgid, "attempted": False, "verified_dead": False}
	grace = max(0, int(grace_s))
	script = (
		f"kill -TERM -- -{pgid} 2>/dev/null; "
		f"i=0; while [ $i -lt {grace * 10} ] && kill -0 -- -{pgid} 2>/dev/null; do sleep 0.1; i=$((i+1)); done; "
		f"kill -KILL -- -{pgid} 2>/dev/null; "
		f"j=0; while [ $j -lt 20 ] && kill -0 -- -{pgid} 2>/dev/null; do sleep 0.1; j=$((j+1)); done; "
		f"if kill -0 -- -{pgid} 2>/dev/null; then echo alive; else echo dead; fi"
	)
	try:
		_rc, out = _remote_oneshot(transport, script, timeout=grace + 8)
	except Exception as exc:  # noqa: BLE001
		return {"pgid": pgid, "attempted": True, "verified_dead": False, "error": f"{type(exc).__name__}: {exc}"}
	return {"pgid": pgid, "attempted": True, "verified_dead": out.strip().endswith("dead")}


def _fingerprint_for_key(server_key) -> str:
	digest = hashlib.sha256(server_key.asbytes()).digest()
	return "SHA256:" + base64.b64encode(digest).decode("ascii").rstrip("=")


def _load_private_key(private_key: str, passphrase: str | None):
	password = passphrase or None
	key_classes = [paramiko.Ed25519Key, paramiko.RSAKey, paramiko.ECDSAKey]
	# DSSKey was removed from newer Paramiko releases. Keep compatibility with
	# old installations without making all private-key auth fail at import time.
	dss_key = getattr(paramiko, "DSSKey", None)
	if dss_key is not None:
		key_classes.append(dss_key)
	for key_cls in key_classes:
		try:
			return key_cls.from_private_key(io.StringIO(private_key), password=password)
		except Exception:
			continue
	frappe.throw("Unsupported or invalid private key.", frappe.ValidationError)


def _connect_transport(connection_doc, limits: dict):
	timeout = int(limits.get("connection_timeout_seconds") or DEFAULT_CONNECTION_TIMEOUT_S)
	sock = socket.create_connection((connection_doc.host, int(connection_doc.port or 22)), timeout=timeout)
	transport = paramiko.Transport(sock)
	transport.banner_timeout = timeout
	transport.handshake_timeout = timeout
	transport.auth_timeout = timeout
	transport.start_client(timeout=timeout)
	server_key = transport.get_remote_server_key()
	fingerprint = _fingerprint_for_key(server_key)
	expected = (connection_doc.host_key_fingerprint or "").strip()
	if fingerprint != expected:
		transport.close()
		frappe.throw(
			f"SSH host key mismatch for {connection_doc.name}. Expected {expected}, got {fingerprint}.",
			frappe.ValidationError,
		)
	if (connection_doc.host_key_type or "").strip() and server_key.get_name() != connection_doc.host_key_type:
		transport.close()
		frappe.throw(
			f"SSH host key type mismatch for {connection_doc.name}. Expected {connection_doc.host_key_type}, got {server_key.get_name()}.",
			frappe.ValidationError,
		)

	if connection_doc.auth_method == "Password":
		transport.auth_password(
			username=connection_doc.username,
			password=connection_doc.get_password("password"),
		)
	else:
		pkey = _load_private_key(
			connection_doc.get_password("private_key"),
			connection_doc.get_password("private_key_passphrase", raise_exception=False),
		)
		transport.auth_publickey(username=connection_doc.username, key=pkey)

	if not transport.is_authenticated():
		transport.close()
		frappe.throw("SSH authentication failed.", frappe.PermissionError)
	return transport, fingerprint, server_key.get_name()


def _run_exec_over_transport(
	transport,
	command: str,
	limits: dict,
	fingerprint: str,
	host_key_type: str,
	stdin_data: bytes | None = None,
) -> SSHExecutionResult:
	channel = transport.open_session(timeout=int(limits.get("connection_timeout_seconds") or DEFAULT_CONNECTION_TIMEOUT_S))
	channel.set_combine_stderr(False)
	# ``remote_kill`` (default on) lets us kill the remote process group on timeout/idle/flood.
	track_pgid = limits.get("remote_kill", True) not in (False, 0, "0")
	channel.exec_command(_wrap_with_pgid(command) if track_pgid else command)
	if stdin_data is not None:
		channel.sendall(stdin_data)
		channel.shutdown_write()

	execution_timeout = int(limits.get("execution_timeout_seconds") or DEFAULT_EXECUTION_TIMEOUT_S)
	idle_timeout = int(limits.get("idle_timeout_seconds") or DEFAULT_IDLE_TIMEOUT_S)
	stdout_limit = int(limits.get("stdout_max_bytes") or DEFAULT_STDOUT_MAX_BYTES)
	stderr_limit = int(limits.get("stderr_max_bytes") or DEFAULT_STDERR_MAX_BYTES)
	combined_limit = int(limits.get("combined_output_max_bytes") or DEFAULT_COMBINED_OUTPUT_MAX_BYTES)
	start = time.monotonic()
	last_progress = start
	stdout = bytearray()
	stderr = bytearray()
	limits_hit = False
	timed_out = False
	idle_timed_out = False
	pgid: int | None = None
	remote_kill: dict | None = None

	def _stop():
		nonlocal remote_kill
		if track_pgid and pgid is not None:
			remote_kill = terminate_remote_group(transport, pgid)
		channel.close()

	while True:
		if track_pgid and pgid is None:
			pgid, stderr = _extract_pgid(stderr)
		now = time.monotonic()
		if now - start > execution_timeout:
			timed_out = True
			limits_hit = True
			_stop()
			break
		if now - last_progress > idle_timeout:
			idle_timed_out = True
			limits_hit = True
			_stop()
			break

		wait_s = min(1.0, max(0.1, idle_timeout - (now - last_progress)))
		ready, _, _ = select.select([channel], [], [], wait_s)
		progress = False

		if ready and channel.recv_ready():
			chunk = channel.recv(min(4096, max(1, stdout_limit - len(stdout))))
			if chunk:
				stdout.extend(chunk)
				progress = True
		if ready and channel.recv_stderr_ready():
			chunk = channel.recv_stderr(min(4096, max(1, stderr_limit - len(stderr))))
			if chunk:
				stderr.extend(chunk)
				progress = True

		if len(stdout) >= stdout_limit or len(stderr) >= stderr_limit or (len(stdout) + len(stderr)) >= combined_limit:
			limits_hit = True
			_stop()
			break

		if progress:
			last_progress = time.monotonic()

		if channel.exit_status_ready():
			while channel.recv_ready() and len(stdout) < stdout_limit:
				chunk = channel.recv(min(4096, max(1, stdout_limit - len(stdout))))
				if not chunk:
					break
				stdout.extend(chunk)
			while channel.recv_stderr_ready() and len(stderr) < stderr_limit:
				chunk = channel.recv_stderr(min(4096, max(1, stderr_limit - len(stderr))))
				if not chunk:
					break
				stderr.extend(chunk)
			break

	if track_pgid and pgid is None:
		pgid, stderr = _extract_pgid(stderr)
	exit_code = channel.recv_exit_status() if channel.exit_status_ready() else None
	wall_s = time.monotonic() - start
	status = "Ok"
	if timed_out:
		status = "Timeout"
	elif idle_timed_out:
		status = "Killed"
	elif exit_code not in (None, 0):
		status = "Error"
	return SSHExecutionResult(
		stdout=stdout.decode("utf-8", errors="replace"),
		stderr=stderr.decode("utf-8", errors="replace"),
		exit_code=exit_code,
		exit_status=status,
		wall_s=wall_s,
		output_bytes=len(stdout) + len(stderr),
		limits_hit=limits_hit,
		host_key_fingerprint=fingerprint,
		host_key_type=host_key_type,
		timed_out=timed_out,
		idle_timed_out=idle_timed_out,
		remote_kill=remote_kill,
	)
