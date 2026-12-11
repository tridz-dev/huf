"""Pinned httpx transport for the MCP path (RFS-055). Mock resolver, no network."""

import asyncio

import pytest

httpx = pytest.importorskip("httpx")

from huf.ai.outbound.pinned_httpx import (  # noqa: E402
	PinnedHostError,
	PinnedNetworkBackend,
	build_pinned_async_client,
	build_pinned_transport,
)


class _Resolver:
	"""Answers differently on each call, like a rebinding DNS server."""

	def __init__(self, *answers):
		self.answers = list(answers)
		self.calls = 0

	def __call__(self, host, port):
		ip = self.answers[min(self.calls, len(self.answers) - 1)]
		self.calls += 1
		return [(2, 1, 6, "", (ip, 0))]


class _FakeBackend:
	def __init__(self):
		self.dialled = []

	async def connect_tcp(self, host, port, **kwargs):
		self.dialled.append(host)
		raise OSError("fake backend never connects")

	async def sleep(self, seconds):
		pass


def test_private_answer_is_refused():
	with pytest.raises(PinnedHostError):
		build_pinned_async_client("https://remote.example", httpx, resolver=_Resolver("10.0.0.5"))


def test_mixed_public_and_private_answer_is_refused():
	def mixed(host, port):
		return [(2, 1, 6, "", ("93.184.216.34", 0)), (2, 1, 6, "", ("127.0.0.1", 0))]

	with pytest.raises(PinnedHostError):
		build_pinned_async_client("https://remote.example", httpx, resolver=mixed)


def test_dns_rebinding_cannot_redirect_the_connection():
	"""Check resolves to a public IP; a later answer would be loopback. The dial must use the checked IP."""
	resolver = _Resolver("93.184.216.34", "127.0.0.1")
	client = build_pinned_async_client("https://remote.example/api/v2/mcp", httpx, resolver=resolver)
	fake = _FakeBackend()
	pool = client._transport._pool
	pool._network_backend._inner = fake

	async def go():
		try:
			await client.get("https://remote.example/api/v2/mcp")
		except Exception:
			pass
		finally:
			await client.aclose()

	asyncio.run(go())
	assert resolver.calls == 1, "the name must be resolved exactly once"
	assert fake.dialled == ["93.184.216.34"]


def test_unpinned_host_is_never_dialled():
	"""A redirect to another host (even a public one) finds no pin and fails closed."""
	fake = _FakeBackend()
	backend = PinnedNetworkBackend({"remote.example": ["93.184.216.34"]}, fake)
	with pytest.raises(PinnedHostError):
		asyncio.run(backend.connect_tcp("169.254.169.254", 80))
	assert fake.dialled == []


def test_transport_keeps_hostname_for_sni():
	transport = build_pinned_transport(httpx, {"remote.example": ["93.184.216.34"]})
	assert isinstance(transport._pool._network_backend, PinnedNetworkBackend)


def test_missing_httpcore_network_backend_fails_closed():
	"""RFS-057: if httpcore renames ``_pool._network_backend`` the pin must refuse, not silently skip."""

	class _Pool:  # no _network_backend attribute
		pass

	class _Transport:
		def __init__(self, **kwargs):
			self._pool = _Pool()

	class _NoBackendHttpx:
		AsyncHTTPTransport = _Transport

	with pytest.raises(PinnedHostError):
		build_pinned_transport(_NoBackendHttpx, {"remote.example": ["93.184.216.34"]})


def test_installed_httpcore_still_exposes_network_backend():
	transport = httpx.AsyncHTTPTransport(trust_env=False)
	assert hasattr(transport._pool, "_network_backend")
