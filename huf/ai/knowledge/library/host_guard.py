"""Private-address guard for bulk sources (S3, SFTP): the same host check Test connection uses."""

from urllib.parse import urlparse

import frappe
from frappe import _


def ensure_host_allowed(host_or_url: str | None) -> None:
	"""Refuse a host that is not on the admin allowlist and resolves to a private/loopback/metadata address."""
	from huf.ai.knowledge.api.connection import BLOCKED, host_allowed

	if not host_allowed(host_or_url):
		frappe.throw(_(BLOCKED), frappe.ValidationError)


def guard_s3_client(client) -> None:
	"""Re-check the target before every request, so a redirect to a private host is refused too."""
	checked: set[str] = set()

	def _before_send(request, **_kwargs):
		host = urlparse(request.url).hostname or ""
		if host not in checked:
			ensure_host_allowed(request.url)
			checked.add(host)

	client.meta.events.register("before-send.s3", _before_send)
