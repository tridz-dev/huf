"""Python sandbox has no network egress path of its own (the broker is the only door)."""

import unittest

from .conftest import SandboxCase, needs_posix, needs_restricted_python


@needs_restricted_python
@needs_posix
class TestNetworkEgress(SandboxCase):
	def _denied(self, code):
		res = self.run_guarded(code)
		self.assertNotEqual(res.exit_status, "Ok", res.stdout)
		return res

	def test_socket_import_blocked(self):
		self._denied("import socket\nsocket.create_connection(('127.0.0.1', 80))")

	def test_urllib_import_blocked(self):
		self._denied("import urllib.request\nurllib.request.urlopen('http://127.0.0.1/')")

	def test_http_client_import_blocked(self):
		self._denied("import http.client")

	def test_requests_import_blocked(self):
		self._denied("import requests")

	def test_dunder_import_socket_blocked(self):
		self._denied("s = __import__('socket')")

	def test_importlib_blocked(self):
		self._denied("import importlib\nimportlib.import_module('socket')")

	def test_ctypes_blocked(self):
		self._denied("import ctypes")

	def test_http_facade_without_broker_fails_closed(self):
		res = self.run_guarded("print(http.request('GET', 'http://127.0.0.1/'))")
		self.assertNotEqual(res.exit_status, "Ok")

	def test_broker_denial_surfaces(self):
		def handler(cap, params):
			return False, "network denied by policy"

		res = self.run_guarded(
			"print(http.request('GET', 'http://example.invalid/'))", broker_handler=handler
		)
		self.assertNotEqual(res.exit_status, "Ok")
		self.assertIn("denied", res.stdout + res.stderr)

	def test_docker_argv_cannot_join_host_network(self):
		from huf.ai.runtime.isolation import reject_docker_args

		self.assertIsNotNone(reject_docker_args(["run", "--network=host", "img"]))
		self.assertIsNotNone(reject_docker_args(["run", "--net", "host", "img"]))


if __name__ == "__main__":
	unittest.main()
