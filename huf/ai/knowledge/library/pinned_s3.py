"""Make a boto3 S3 client connect to a pre-validated IP while keeping the hostname for TLS SNI,
certificate checks and the Host header (urllib3 dials ``_dns_host`` but verifies ``host``)."""

from __future__ import annotations

from urllib.parse import urlparse

from botocore.awsrequest import (
	AWSHTTPConnection,
	AWSHTTPConnectionPool,
	AWSHTTPSConnection,
	AWSHTTPSConnectionPool,
)

from huf.ai.knowledge.library.pinned_ip import resolve_pinned_ip


def _pinned_classes(pins: dict[str, str], resolver=None):
	def _pin(host: str, port: int) -> str:
		if host not in pins:  # e.g. a redirect to another host: resolve and validate now, once
			pins[host] = resolve_pinned_ip(host, port, resolver)
		return pins[host]

	def _dial(conn, base):
		# ``host`` derives from ``_dns_host``: swap only for the socket connect, so SNI,
		# certificate verification and the Host header keep the real hostname.
		name = conn._dns_host
		conn._dns_host = _pin(conn.host, conn.port)
		try:
			return base._new_conn(conn)
		finally:
			conn._dns_host = name

	class PinnedHTTP(AWSHTTPConnection):
		def _new_conn(self):
			return _dial(self, AWSHTTPConnection)

	class PinnedHTTPS(AWSHTTPSConnection):
		def _new_conn(self):
			return _dial(self, AWSHTTPSConnection)

	class PoolHTTP(AWSHTTPConnectionPool):
		ConnectionCls = PinnedHTTP

	class PoolHTTPS(AWSHTTPSConnectionPool):
		ConnectionCls = PinnedHTTPS

	return {"http": PoolHTTP, "https": PoolHTTPS}


def pin_s3_client(client, endpoint_url: str, resolver=None) -> dict[str, str]:
	"""Resolve the endpoint once, validate it, and route all of the client's connections to that IP."""
	parsed = urlparse(endpoint_url)
	host = parsed.hostname or ""
	port = parsed.port or (80 if parsed.scheme == "http" else 443)
	pins = {host: resolve_pinned_ip(host, port, resolver)}
	classes = _pinned_classes(pins, resolver)
	session = client._endpoint.http_session
	session._pool_classes_by_scheme = classes
	session._manager.pool_classes_by_scheme = classes
	return pins
