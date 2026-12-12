"""SSH transport: host-key pinning, auth failure, connect timeout, exit codes, output caps, remote kill."""

import socket

import frappe
import paramiko
import pytest

from huf.ai.tools.execution import ssh_transport as tr

from ._fakes import FakeChannel, FakeFrappe, FakeHostKey, FakeTransport, conn_doc

LIMITS = {"connection_timeout_seconds": 3}


@pytest.fixture
def fake_frappe(monkeypatch):
	fake = FakeFrappe()
	monkeypatch.setattr(tr, "frappe", fake)
	return fake


def _patch_connect(monkeypatch, transport, seen=None):
	def create_connection(addr, timeout=None):
		if seen is not None:
			seen.append((addr, timeout))
		return object()

	monkeypatch.setattr(tr.socket, "create_connection", create_connection)
	monkeypatch.setattr(paramiko, "Transport", lambda sock: transport)
	return transport


def _pinned(key=None):
	return tr._fingerprint_for_key(key or FakeHostKey())


class TestHostKeyPinning:
	def test_matching_fingerprint_authenticates(self, monkeypatch, fake_frappe):
		t = _patch_connect(monkeypatch, FakeTransport())
		doc = conn_doc(host_key_fingerprint=_pinned())
		transport, fp, key_type = tr._connect_transport(doc, LIMITS)
		assert transport is t and fp == _pinned() and key_type == "ssh-ed25519"
		assert t.auth_calls[0][0] == "password" and not t.closed

	def test_mismatch_aborts_before_auth_and_closes(self, monkeypatch, fake_frappe):
		t = _patch_connect(monkeypatch, FakeTransport(key=FakeHostKey(b"attacker-key")))
		doc = conn_doc(host_key_fingerprint=_pinned())
		with pytest.raises(frappe.ValidationError, match="host key mismatch"):
			tr._connect_transport(doc, LIMITS)
		assert t.closed and t.auth_calls == []  # credentials never sent to an unpinned host

	@pytest.mark.parametrize("pin", ["", "   ", None])
	def test_empty_pin_never_matches(self, monkeypatch, fake_frappe, pin):
		t = _patch_connect(monkeypatch, FakeTransport())
		with pytest.raises(frappe.ValidationError):
			tr._connect_transport(conn_doc(host_key_fingerprint=pin), LIMITS)
		assert t.auth_calls == []

	def test_pin_whitespace_is_trimmed(self, monkeypatch, fake_frappe):
		_patch_connect(monkeypatch, FakeTransport())
		tr._connect_transport(conn_doc(host_key_fingerprint=f"  {_pinned()}\n"), LIMITS)

	def test_pin_is_case_sensitive(self, monkeypatch, fake_frappe):
		t = _patch_connect(monkeypatch, FakeTransport())
		with pytest.raises(frappe.ValidationError):
			tr._connect_transport(conn_doc(host_key_fingerprint=_pinned().lower()), LIMITS)
		assert t.auth_calls == []

	def test_key_type_mismatch_rejected(self, monkeypatch, fake_frappe):
		t = _patch_connect(monkeypatch, FakeTransport(key=FakeHostKey(name="ssh-rsa")))
		doc = conn_doc(host_key_fingerprint=_pinned(FakeHostKey(name="ssh-rsa")), host_key_type="ssh-ed25519")
		with pytest.raises(frappe.ValidationError, match="key type mismatch"):
			tr._connect_transport(doc, LIMITS)
		assert t.closed and t.auth_calls == []

	def test_fingerprint_format(self):
		fp = tr._fingerprint_for_key(FakeHostKey(b"abc"))
		assert fp.startswith("SHA256:") and "=" not in fp

	def test_unauthenticated_transport_is_permission_error(self, monkeypatch, fake_frappe):
		t = _patch_connect(monkeypatch, FakeTransport(authenticated=False))
		with pytest.raises(frappe.PermissionError, match="authentication failed"):
			tr._connect_transport(conn_doc(host_key_fingerprint=_pinned()), LIMITS)
		assert t.closed


class TestConnectTimeout:
	def test_timeout_and_port_default_passed_to_socket(self, monkeypatch, fake_frappe):
		seen = []
		_patch_connect(monkeypatch, FakeTransport(), seen)
		tr._connect_transport(conn_doc(host_key_fingerprint=_pinned(), port=0), LIMITS)
		assert seen == [(("10.0.0.5", 22), 3)]

	def test_socket_timeout_propagates(self, monkeypatch, fake_frappe):
		def boom(addr, timeout=None):
			raise TimeoutError("timed out")

		monkeypatch.setattr(tr.socket, "create_connection", boom)
		with pytest.raises(socket.timeout):
			tr._connect_transport(conn_doc(), LIMITS)

	def test_default_timeout_when_limit_missing(self, monkeypatch, fake_frappe):
		seen = []
		_patch_connect(monkeypatch, FakeTransport(), seen)
		tr._connect_transport(conn_doc(host_key_fingerprint=_pinned()), {})
		assert seen[0][1] == tr.DEFAULT_CONNECTION_TIMEOUT_S


def _run(channel, **limits):
	limits.setdefault("remote_kill", False)
	return tr._run_exec_over_transport(FakeTransport(channel), "echo hi", limits, "fp", "ssh-ed25519")


class TestExecution:
	def test_clean_exit(self):
		ch = FakeChannel(out=[b"hi\n"], exit_code=0)
		res = _run(ch, execution_timeout_seconds=5, idle_timeout_seconds=5)
		assert (res.exit_status, res.exit_code, res.stdout) == ("Ok", 0, "hi\n")
		assert not res.limits_hit
		ch.close()

	@pytest.mark.parametrize("code", [1, 2, 127, 255])
	def test_nonzero_exit_is_error(self, code):
		ch = FakeChannel(out=[b"x"], exit_code=code)
		res = _run(ch, execution_timeout_seconds=5, idle_timeout_seconds=5)
		assert res.exit_status == "Error" and res.exit_code == code
		ch.close()

	def test_wall_timeout_kills_and_closes(self):
		ch = FakeChannel()
		res = _run(ch, execution_timeout_seconds=1, idle_timeout_seconds=60)
		assert res.timed_out and res.exit_status == "Timeout" and res.limits_hit and ch.closed

	def test_idle_timeout_is_killed_status(self):
		ch = FakeChannel()
		res = _run(ch, execution_timeout_seconds=60, idle_timeout_seconds=1)
		assert res.idle_timed_out and res.exit_status == "Killed" and ch.closed

	def test_stdout_cap_stops_reading(self):
		ch = FakeChannel(out=[b"A" * 4096] * 8)
		res = _run(ch, execution_timeout_seconds=10, idle_timeout_seconds=10, stdout_max_bytes=8192)
		assert res.limits_hit and ch.closed and len(res.stdout) <= 8192

	def test_stderr_cap_stops_reading(self):
		ch = FakeChannel(err=[b"E" * 4096] * 8)
		res = _run(ch, execution_timeout_seconds=10, idle_timeout_seconds=10, stderr_max_bytes=8192)
		assert res.limits_hit and ch.closed and len(res.stderr) <= 8192

	def test_combined_cap_stops_reading(self):
		ch = FakeChannel(out=[b"A" * 4096] * 3, err=[b"E" * 4096] * 3)
		res = _run(ch, execution_timeout_seconds=10, idle_timeout_seconds=10, combined_output_max_bytes=8192)
		assert res.limits_hit and res.output_bytes <= 8192 + 4096

	def test_invalid_utf8_output_is_replaced_not_raised(self):
		ch = FakeChannel(out=[b"\xff\xfe ok"], exit_code=0)
		res = _run(ch, execution_timeout_seconds=5, idle_timeout_seconds=5)
		assert "ok" in res.stdout
		ch.close()


class TestPgidMarker:
	def test_wrapper_announces_pgid_on_stderr(self):
		assert tr._wrap_with_pgid("ls").startswith('echo "HUF_PGID:$$" >&2; ls')

	def test_marker_stripped_from_head_of_stderr(self):
		ch = FakeChannel(err=[b"HUF_PGID:4242\nreal error\n"], exit_code=1)
		res = tr._run_exec_over_transport(FakeTransport(ch), "x", {"execution_timeout_seconds": 5}, "fp", "k")
		assert res.stderr == "real error\n"
		ch.close()

	def test_stdout_cannot_spoof_marker(self):
		ch = FakeChannel(out=[b"HUF_PGID:1\n"], exit_code=0)
		res = tr._run_exec_over_transport(FakeTransport(ch), "x", {"execution_timeout_seconds": 5}, "fp", "k")
		assert res.stdout == "HUF_PGID:1\n"
		ch.close()

	def test_late_stderr_marker_is_not_stripped(self):
		pgid, rest = tr._extract_pgid(bytearray(b"noise\nHUF_PGID:7\n"))
		assert pgid is None and rest == bytearray(b"noise\nHUF_PGID:7\n")

	@pytest.mark.parametrize("raw", [b"HUF_PGID:abc\nrest", b"HUF_PGID:12", b"HUF_PGID:-5\n"])
	def test_malformed_marker_ignored(self, raw):
		pgid, rest = tr._extract_pgid(bytearray(raw))
		assert pgid is None and rest == bytearray(raw)

	def test_timeout_triggers_remote_group_kill(self, monkeypatch):
		kills = []
		monkeypatch.setattr(tr, "terminate_remote_group", lambda t, pgid: kills.append(pgid) or {"pgid": pgid})
		ch = FakeChannel(err=[b"HUF_PGID:999\n"])
		res = tr._run_exec_over_transport(
			FakeTransport(ch), "sleep 99", {"execution_timeout_seconds": 1, "idle_timeout_seconds": 60}, "fp", "k"
		)
		assert res.timed_out and kills == [999] and res.remote_kill == {"pgid": 999}

	@pytest.mark.parametrize("pgid", [0, 1, -3])
	def test_refuses_to_kill_pid_one_or_negative(self, pgid):
		out = tr.terminate_remote_group(FakeTransport(), pgid)
		assert out["attempted"] is False and out["verified_dead"] is False
