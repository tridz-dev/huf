"""Playwright screenshot. Playwright is optional; absent -> ``unavailable``."""

from __future__ import annotations

import base64
import hashlib
import ipaddress
import socket
from urllib.parse import urlparse

from .schema import MAX_ARTIFACT_BYTES, OpError


def check_url(url, allow_private=False):
	if not isinstance(url, str):
		raise OpError("invalid_params", "url required")
	u = urlparse(url)
	if u.scheme not in ("http", "https") or not u.hostname:
		raise OpError("invalid_url", "only http(s) URLs are allowed")
	if allow_private:
		return url
	try:
		infos = socket.getaddrinfo(u.hostname, None)
	except OSError:
		raise OpError("invalid_url", "host does not resolve") from None
	for info in infos:
		ip = ipaddress.ip_address(info[4][0])
		if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
			raise OpError("blocked_url", "private and loopback addresses are blocked")
	return url


def screenshot(ex, params):
	url = check_url(params.get("url"), ex.allow_private_urls)
	try:
		from playwright.sync_api import sync_playwright
	except ImportError:
		raise OpError("unavailable", "playwright is not installed on this runner") from None
	with sync_playwright() as pw:
		browser = pw.chromium.launch()
		try:
			page = browser.new_page()
			page.goto(url, timeout=20_000)
			png = page.screenshot(full_page=bool(params.get("full_page")))
		finally:
			browser.close()
	if len(png) > MAX_ARTIFACT_BYTES:
		raise OpError("too_large", "screenshot exceeds artifact size limit")
	result = {"mime": "image/png", "size": len(png), "sha256": hashlib.sha256(png).hexdigest()}
	if params.get("path"):
		f = ex.ws.resolve(params["path"], must_exist=False)
		f.parent.mkdir(parents=True, exist_ok=True)
		f.write_bytes(png)
		result["path"] = ex.ws.rel(f)
	result["data_b64"] = base64.b64encode(png).decode()
	return result
