"""SSH exec loop closes the remote channel on timeout / idle / output flood (fake channel, no network)."""

import socket
import unittest

from huf.ai.tools import ssh_execution as ssh


class FakeChannel:
	"""select()-able channel: a socketpair gives a real fileno; the peer end stays silent unless fed."""

	def __init__(self, chunks=None, exit_code=None):
		self._a, self._b = socket.socketpair()
		self.closed = False
		self.exec_cmd = None
		self._chunks = list(chunks or [])
		self._exit = exit_code
		if self._chunks:
			self._b.send(b"x")  # make fileno readable

	def fileno(self):
		return self._a.fileno()

	def set_combine_stderr(self, v):
		pass

	def exec_command(self, c):
		self.exec_cmd = c

	def recv_ready(self):
		return bool(self._chunks)

	def recv(self, n):
		if not self._chunks:
			return b""
		chunk = self._chunks.pop(0)
		if not self._chunks:
			try:
				self._a.recv(1)
			except OSError:
				pass
		return chunk[:n]

	def recv_stderr_ready(self):
		return False

	def recv_stderr(self, n):
		return b""

	def exit_status_ready(self):
		return self._exit is not None and not self._chunks

	def recv_exit_status(self):
		return self._exit

	def close(self):
		self.closed = True
		for s in (self._a, self._b):
			try:
				s.close()
			except OSError:
				pass


class FakeTransport:
	def __init__(self, channel):
		self.channel = channel

	def open_session(self, timeout=None):
		return self.channel


def _run(channel, **limits):
	limits.setdefault("remote_kill", False)
	return ssh._run_exec_over_transport(FakeTransport(channel), "echo hi", limits, "fp", "ssh-ed25519")


class TestSshRemoteTermination(unittest.TestCase):
	def test_execution_timeout_closes_channel(self):
		ch = FakeChannel()
		res = _run(ch, execution_timeout_seconds=1, idle_timeout_seconds=60)
		self.assertTrue(res.timed_out)
		self.assertEqual(res.exit_status, "Timeout")
		self.assertTrue(ch.closed)
		self.assertTrue(res.limits_hit)

	def test_idle_timeout_closes_channel(self):
		ch = FakeChannel()
		res = _run(ch, execution_timeout_seconds=60, idle_timeout_seconds=1)
		self.assertTrue(res.idle_timed_out)
		self.assertEqual(res.exit_status, "Killed")
		self.assertTrue(ch.closed)

	def test_stdout_flood_closes_channel_and_caps(self):
		ch = FakeChannel(chunks=[b"A" * 4096] * 8)
		res = _run(ch, execution_timeout_seconds=10, idle_timeout_seconds=10, stdout_max_bytes=8192)
		self.assertTrue(res.limits_hit)
		self.assertTrue(ch.closed)
		self.assertLessEqual(len(res.stdout), 8192)

	def test_clean_exit_does_not_force_close(self):
		ch = FakeChannel(chunks=[b"hi\n"], exit_code=0)
		res = _run(ch, execution_timeout_seconds=10, idle_timeout_seconds=10)
		self.assertEqual(res.exit_status, "Ok")
		self.assertEqual(res.stdout, "hi\n")
		self.assertFalse(ch.closed)
		ch.close()

	def test_nonzero_exit_is_error(self):
		ch = FakeChannel(chunks=[b"x"], exit_code=3)
		res = _run(ch, execution_timeout_seconds=10, idle_timeout_seconds=10)
		self.assertEqual(res.exit_status, "Error")
		self.assertEqual(res.exit_code, 3)
		ch.close()

	def test_command_is_passed_verbatim_not_via_shell_wrapper(self):
		ch = FakeChannel(chunks=[b"x"], exit_code=0)
		_run(ch, execution_timeout_seconds=5, idle_timeout_seconds=5)
		self.assertEqual(ch.exec_cmd, "echo hi")
		ch.close()


class TestSshPrivilegeGuards(unittest.TestCase):
	def test_transport_closed_even_when_run_fails(self):
		from unittest import mock

		class Call:
			name = "C1"
			ssh_connection = "conn"

			def save(self, **kw):
				pass

		closed = []

		class T:
			def close(self):
				closed.append(1)

		with (
			mock.patch.object(ssh, "frappe") as fr,
			mock.patch.object(ssh, "_validate_agent_connection_for_user"),
			mock.patch.object(ssh, "_acquire_connection_slot"),
			mock.patch.object(ssh, "_release_connection_slot") as rel,
			mock.patch.object(ssh, "_connect_transport", return_value=(T(), "fp", "k")),
			mock.patch.object(ssh, "_run_exec_over_transport", side_effect=RuntimeError("boom")),
		):
			fr.get_doc.return_value = Call()
			fr.ValidationError = ValueError
			ssh.execute_job(
				"C1", "ls", {"limits": {}}, acting_user="u", connection_name="conn", agent_name="a"
			)
		self.assertEqual(closed, [1])
		rel.assert_called_once()

	def test_missing_acting_user_refuses(self):
		from unittest import mock

		class Call:
			name = "C1"
			ssh_connection = "conn"

			def save(self, **kw):
				pass

		with mock.patch.object(ssh, "frappe") as fr, mock.patch.object(ssh, "_connect_transport") as conn:
			fr.get_doc.return_value = Call()
			fr.ValidationError = ValueError
			ssh.execute_job(
				"C1", "ls", {"limits": {}}, acting_user=None, connection_name="conn", agent_name="a"
			)
		conn.assert_not_called()


if __name__ == "__main__":
	unittest.main()
