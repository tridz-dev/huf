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
	ssrf._send("GET", "https://remote.example/x", ["93.184.216.34"], trust_env=False)
	assert seen["trust_env"] is False
	assert not seen["proxies"]


def test_send_default_keeps_requests_trust_env(monkeypatch):
	seen = {}

	def fake_request(self, method, url, **kwargs):
		seen["trust_env"] = self.trust_env
		return requests.Response()

	monkeypatch.setattr(requests.Session, "request", fake_request)
	ssrf._send("GET", "https://other.example/x", ["93.184.216.34"])
	assert seen["trust_env"] is True


def test_probe_client_passes_trust_env_false(monkeypatch):
	import types

	from huf.ai.remote_site import binding

	seen = {}

	class Resp:
		status_code = 200
		headers = {"content-type": "application/json"}
		content = b"{}"

	def fake_send(method, url, ips, **kw):
		seen.update(kw)
		return Resp()

	site = types.SimpleNamespace(site_url="https://r.example", tls_verify=1)
	cred = types.SimpleNamespace(site="s", name="C", get_password=lambda f: "x")
	monkeypatch.setattr(binding, "frappe", types.SimpleNamespace(get_doc=lambda *a: site))
	monkeypatch.setattr(ssrf, "resolve_public_ips", lambda url, **k: (["93.184.216.34"], None))
	monkeypatch.setattr(ssrf, "_send", fake_send)
	client = binding._build_probe_client(cred)
	assert client._rest_get("/x") == {}
	assert seen["trust_env"] is False


# -- tls_verify gating ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
	"conf,requested,expected",
	[
		({}, 1, True),
		({}, 0, True),
		({"developer_mode": 1}, 0, False),
		({"huf_remote_allow_insecure_tls": 1}, 0, False),
		({"developer_mode": 0, "huf_remote_allow_insecure_tls": 0}, 0, True),
	],
)
def test_effective_tls_verify(monkeypatch, conf, requested, expected):
	monkeypatch.setattr(ssrf, "_site_conf", lambda: conf)
	assert ssrf.effective_tls_verify(requested) is expected


def test_insecure_tls_logs_warning(monkeypatch, caplog):
	monkeypatch.setattr(ssrf, "_site_conf", lambda: {"huf_remote_allow_insecure_tls": 1})
	with caplog.at_level("WARNING", logger="huf.remote_private_hosts"):
		assert ssrf.effective_tls_verify(0) is False
	assert "Insecure TLS" in caplog.text


def test_mcp_client_verify_forced_without_flag(monkeypatch):
	import types

	from huf.ai import mcp_client

	vals = {"Remote Credential": "S", "Remote Site": 0}
	fake = types.SimpleNamespace(db=types.SimpleNamespace(get_value=lambda dt, n, f: vals[dt]))
	monkeypatch.setattr(mcp_client, "frappe", fake)
	server = types.SimpleNamespace(managed_by_credential="C")
	monkeypatch.setattr(ssrf, "_site_conf", lambda: {})
	assert mcp_client._remote_site_verify(server) is True
	monkeypatch.setattr(ssrf, "_site_conf", lambda: {"huf_remote_allow_insecure_tls": 1})
	assert mcp_client._remote_site_verify(server) is False


def test_remote_site_validate_rejects_insecure_without_flag(monkeypatch):
	import types

	from huf.huf.doctype.remote_site import remote_site as mod

	class Thrown(Exception):
		pass

	def throw(msg):
		raise Thrown(msg)

	monkeypatch.setattr(mod, "frappe", types.SimpleNamespace(throw=throw))
	monkeypatch.setattr(mod, "_", lambda s: s)
	monkeypatch.setattr(mod.policy, "normalise_site_url", lambda u: (u, None))
	doc = types.SimpleNamespace(site_url="https://r.example", tls_verify=0)
	monkeypatch.setattr(ssrf, "_site_conf", lambda: {})
	with pytest.raises(Thrown):
		mod.RemoteSite.validate(doc)
	monkeypatch.setattr(ssrf, "_site_conf", lambda: {"huf_remote_allow_insecure_tls": 1})
	mod.RemoteSite.validate(doc)
	doc.tls_verify = 1
	monkeypatch.setattr(ssrf, "_site_conf", lambda: {})
	mod.RemoteSite.validate(doc)


# -- RFS-060: huf_remote_allow_private_hosts ---------------------------------------------------------

from unittest.mock import patch  # noqa: E402

from huf.ai.remote_site import policy  # noqa: E402


def _conf(dev=True, flag=True):
	return patch.object(
		ssrf, "_site_conf", return_value={"developer_mode": int(dev), "huf_remote_allow_private_hosts": int(flag)}
	)


def _resolve(url, ip, **conf):
	resolver = lambda host, port: [(2, 1, 6, "", (ip, 0))]  # noqa: E731
	with _conf(**conf):
		return ssrf.resolve_public_ips(url, resolver=resolver)


@pytest.mark.parametrize("ip", ["127.0.0.1", "::1", "10.1.2.3", "172.16.5.5", "192.168.1.9", "::ffff:127.0.0.1"])
def test_flag_allows_loopback_and_rfc1918(ip):
	ips, error = _resolve("http://dev.local:8000", ip)
	assert error is None and ips == [ip]


@pytest.mark.parametrize(
	"ip",
	[
		"169.254.169.254",
		"169.254.1.1",
		"fe80::1",
		"fd00:ec2::254",
		"0.0.0.0",
		"224.0.0.1",
		"::ffff:169.254.169.254",
		"::ffff:0.0.0.0",
		"64:ff9b::a9fe:a9fe",
		"64:ff9b::7f00:1",
		"64:ff9b::a00:1",
	],
)
def test_flag_still_blocks_link_local_metadata_and_mapped_forms(ip):
	ips, error = _resolve("http://dev.local:8000", ip)
	assert ips is None and error


@pytest.mark.parametrize("kw", [{"dev": False}, {"flag": False}, {"dev": False, "flag": False}])
@pytest.mark.parametrize("ip", ["127.0.0.1", "10.0.0.1", "::ffff:127.0.0.1"])
def test_flag_needs_developer_mode_and_the_flag(ip, kw):
	ips, error = _resolve("https://dev.local", ip, **kw)
	assert ips is None and error


def test_nat64_of_metadata_is_blocked_without_the_flag_too():
	assert not ssrf._is_public_ip("64:ff9b::a9fe:a9fe")
	assert ssrf._is_public_ip("64:ff9b::808:808")  # 8.8.8.8 stays public


def test_every_private_use_logs_a_warning(caplog):
	with caplog.at_level("WARNING", logger="huf.remote_private_hosts"):
		_resolve("http://dev.local:8000", "127.0.0.1")
		_resolve("http://dev.local:8000", "10.0.0.2")
	assert len([r for r in caplog.records if "huf_remote_allow_private_hosts" in r.message]) == 2


def test_public_address_does_not_log(caplog):
	with caplog.at_level("WARNING", logger="huf.remote_private_hosts"):
		ips, error = _resolve("https://example.com", "93.184.216.34")
	assert error is None and not caplog.records


@pytest.mark.parametrize(
	"url, ok",
	[
		("http://127.0.0.1:8000", True),
		("http://localhost:8000", True),
		("http://10.0.0.5", True),
		("http://[::1]:8000", True),
		("http://169.254.169.254", False),
		("http://example.com", False),
		("http://8.8.8.8", False),
		("https://127.0.0.1:8000", True),
	],
)
def test_normalise_site_url_http_only_for_private_hosts_with_flag(url, ok):
	with _conf():
		root, error = policy.normalise_site_url(url)
	assert (error is None) == ok
	if ok:
		assert root.startswith(url.split("://")[0] + "://")


@pytest.mark.parametrize("kw", [{"dev": False}, {"flag": False}])
def test_normalise_site_url_rejects_http_without_dev_flag(kw):
	with _conf(**kw):
		assert policy.normalise_site_url("http://127.0.0.1:8000")[1]


# -- RFS-064: name-based loopback hosts --------------------------------------------------------------


def _norm(url, ip, **conf):
	resolver = lambda host, port: [(2, 1, 6, "", (ip, 0))]  # noqa: E731
	with _conf(**conf):
		return policy.normalise_site_url(url, resolver=resolver)


def test_name_resolving_only_to_loopback_accepts_http():
	root, error = _norm("http://erp.rfs.localhost:8430", "127.0.0.1")
	assert error is None and root == "http://erp.rfs.localhost:8430"


@pytest.mark.parametrize("ip", ["10.0.0.5", "8.8.8.8", "169.254.169.254"])
def test_name_resolving_elsewhere_still_needs_https(ip):
	assert _norm("http://erp.example.test:8000", ip)[1]


def test_name_loopback_needs_dev_flag():
	assert _norm("http://erp.rfs.localhost:8430", "127.0.0.1", flag=False)[1]
	assert _norm("http://erp.rfs.localhost:8430", "127.0.0.1", dev=False)[1]


def test_mixed_resolution_is_refused():
	resolver = lambda host, port: [(2, 1, 6, "", ("127.0.0.1", 0)), (2, 1, 6, "", ("10.0.0.1", 0))]  # noqa: E731
	with _conf():
		assert policy.normalise_site_url("http://a.localhost:8000", resolver=resolver)[1]


def test_private_host_log_carries_no_hostname_or_credentials(caplog):
	import logging

	from huf.ai.outbound import ssrf

	with patch.object(ssrf, "private_hosts_enabled", return_value=True), patch.object(
		ssrf.socket, "getaddrinfo", return_value=[(2, 1, 6, "", ("127.0.0.1", 0))]
	), caplog.at_level(logging.WARNING):
		ips, err = ssrf.resolve_public_ips("http://user:hunter2@localhost:8000/x")
	assert ips and not err
	assert "hunter2" not in caplog.text and "user" not in caplog.text
