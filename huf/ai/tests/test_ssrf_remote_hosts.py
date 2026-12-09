"""SSRF transport rules for remote sites: proxy env ignored, private-host flag (RFS-057/060). No network."""

import pytest
import requests

from huf.ai.outbound import ssrf


def test_send_ignores_proxy_environment(monkeypatch):
	monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
	seen = {}

	def fake_request(self, method, url, **kwargs):
		seen["trust_env"] = self.trust_env
		seen["proxies"] = self.merge_environment_settings(url, {}, None, None, None)["proxies"]
		return requests.Response()

	monkeypatch.setattr(requests.Session, "request", fake_request)
	ssrf._send("GET", "https://remote.example/x", ["93.184.216.34"])
	assert seen["trust_env"] is False
	assert not seen["proxies"]
