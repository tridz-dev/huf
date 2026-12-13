"""DNS-pinned httpx client for the MCP transport (RFS-055).

``ssrf.py`` pins ``requests``/``urllib3`` connections. The MCP client talks through httpx, so this module
gives it the same guarantee: the host name is resolved once, every address is checked, and the TCP
connection is dialled to exactly those addresses. The URL host is left untouched, so the ``Host`` header,
TLS SNI and certificate verification still use the name (a rebinding answer cannot change them).

Streamable HTTP takes an ``http_client`` so it can use this. The SSE client builds its own httpx client and
cannot, so managed remote sites must use ``transport_type = http``.
"""

from urllib.parse import urlparse

from huf.ai.outbound.ssrf import resolve_public_ips


class PinnedHostError(Exception):
	"""The URL failed the SSRF check, so no client is built."""


class PinnedNetworkBackend:
	"""httpcore network backend that dials pre-validated addresses for pinned host names."""

	def __init__(self, pins, inner):
		self._pins = {str(host).rstrip(".").lower(): list(ips) for host, ips in pins.items()}
		self._inner = inner

	async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
		ips = self._pins.get(str(host).rstrip(".").lower())
		if not ips:
			# An unpinned host (e.g. a redirect target) is never dialled: fail closed.
			raise PinnedHostError(f"Host {host} is not pinned for this connection")
		last_error = None
		for ip in ips:
			try:
				return await self._inner.connect_tcp(
					ip, port, timeout=timeout, local_address=local_address, socket_options=socket_options
				)
			except Exception as exc:  # try the next validated address
				last_error = exc
		raise last_error

	async def connect_unix_socket(self, *args, **kwargs):
		raise PinnedHostError("Unix sockets are not allowed")

	async def sleep(self, seconds):
		await self._inner.sleep(seconds)


def build_pinned_transport(httpx_module, pins, verify=True):
	"""An ``AsyncHTTPTransport`` whose pool only dials ``pins`` ({host: [ip, ...]})."""
	transport = httpx_module.AsyncHTTPTransport(verify=verify, trust_env=False)
	pool = getattr(transport, "_pool", None)
	if pool is None or not hasattr(pool, "_network_backend"):
		# httpcore internals changed: without the hook the pin would silently not apply (RFS-057).
		raise PinnedHostError("Cannot pin the connection: httpcore pool internals are not as expected")
	pool._network_backend = PinnedNetworkBackend(pins, pool._network_backend)
	return transport


def build_pinned_async_client(url, httpx_module, headers=None, timeout=30.0, verify=True, resolver=None):
	"""Resolve and check ``url`` once, then return an httpx AsyncClient pinned to the checked addresses.

	Redirects are off: a Frappe site has no reason to redirect an API endpoint, and the pinned backend
	refuses any other host anyway.
	"""
	ips, error = resolve_public_ips(url, resolver=resolver)
	if error:
		raise PinnedHostError(error)
	host = urlparse(url).hostname
	return httpx_module.AsyncClient(
		headers=headers,
		timeout=httpx_module.Timeout(timeout, read=timeout),
		follow_redirects=False,
		transport=build_pinned_transport(httpx_module, {host: ips}, verify=verify),
	)
