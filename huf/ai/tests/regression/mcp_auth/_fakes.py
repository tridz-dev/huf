"""Deterministic fakes for the MCP auth regression suite: no network, no site, no LLM.

`Env` swaps the `frappe` name inside the MCP auth modules for `FakeFrappe`, replaces `requests.get/post`
with `FakeNet` (a routed fake authorization server that follows redirects like requests does) and
`socket.getaddrinfo` with `FakeDNS`. Any real socket use fails loudly.
"""

import ipaddress
import logging
import socket
from datetime import datetime, timedelta
from types import SimpleNamespace

import requests

MCP_URL = "https://mcp.example.com/mcp"
AS_URL = "https://auth.example.com"
PRM_URL = "https://mcp.example.com/.well-known/oauth-protected-resource/mcp"
CALLBACK = "https://huf.example.com/mcp-oauth-callback"
PUBLIC_IP = "93.184.216.34"


class FakeError(Exception):
    pass


PermissionErr, AuthErr, DoesNotExist, ValidationErr = (type(n, (FakeError,), {}) for n in
                                                       ("PermissionErr", "AuthErr", "DoesNotExist", "ValidationErr"))


class FakeResponse:
    def __init__(self, status=200, body=None, headers=None, text=None):
        self.status_code = status
        self._body = body
        self.headers = dict(headers or {})
        self.text = text if text is not None else (repr(body) if body is not None else "")

    @property
    def ok(self):
        return self.status_code < 400

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}", response=self)


class FakeDNS:
    def __init__(self):
        self.table = {h: [PUBLIC_IP] for h in ("mcp.example.com", "auth.example.com", "huf.example.com", "other.example.net")}
        self.table.update({"internal.corp": ["10.0.0.5"], "localhost": ["127.0.0.1"], "rebind.example.org": [PUBLIC_IP]})
        self.rebind = {}  # host -> list of answers, consumed in order, last one sticks
        self.lookups = []

    def __call__(self, host, port=None, *a, **k):
        self.lookups.append(host)
        try:
            ipaddress.ip_address(host)
            ips = [host]
        except ValueError:
            if host in self.rebind:
                seq = self.rebind[host]
                ips = seq.pop(0) if len(seq) > 1 else seq[0]
            elif host in self.table:
                ips = self.table[host]
            else:
                raise socket.gaierror(f"no such host {host}")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0)) for ip in ips]


class FakeNet:
    """Routed fake HTTP. Route value: dict/list body, Exception (raised), or callable(req)->FakeResponse."""

    def __init__(self, dns):
        self.dns = dns
        self.routes = {}
        self.log = []
        self.connects = []

    def route(self, method, url, body=None, status=200, headers=None, text=None):
        self.routes[(method.upper(), url)] = (body, status, headers, text)

    def requests_for(self, method=None, prefix=None):
        return [r for r in self.log if (method is None or r.method == method.upper())
                and (prefix is None or r.url.startswith(prefix))]

    def urls(self, method="GET"):
        return [r.url for r in self.requests_for(method)]

    def private_connects(self):
        out = []
        for url, ips in self.connects:
            if any(not ipaddress.ip_address(ip).is_global for ip in ips):
                out.append(url)
        return out

    def send(self, method, url, ips, **kw):
        """Stand-in for the pinned sender: connects to the already validated `ips`, never re-resolves."""
        return self._do(method.upper(), url, kw, pinned=list(ips))

    def _do(self, method, url, kw, pinned=None):
        allow = kw.get("allow_redirects", True)
        for hop in range(6):
            host = requests.utils.urlparse(url).hostname
            try:
                ips = pinned or [i[4][0] for i in self.dns(host)]
            except socket.gaierror as exc:
                raise requests.ConnectionError(str(exc))
            self.connects.append((url, ips))
            req = SimpleNamespace(method=method, url=url, data=kw.get("data"), json=kw.get("json"),
                                  headers=kw.get("headers") or {}, hop=hop)
            self.log.append(req)
            route = self.routes.get((method, url))
            if route is None:
                return FakeResponse(404)
            body, status, headers, text = route
            if isinstance(body, Exception):
                raise body
            if callable(body):
                resp = body(req)
                if isinstance(resp, Exception):
                    raise resp
            else:
                resp = FakeResponse(status, body, headers, text)
            if allow and resp.status_code in (301, 302, 307) and "Location" in resp.headers:
                url = resp.headers["Location"]
                continue
            return resp
        raise requests.TooManyRedirects("loop")

    def get(self, url, **kw):
        return self._do("GET", url, kw)

    def post(self, url, **kw):
        return self._do("POST", url, kw)


class FakeCache:
    def __init__(self):
        self.now = 0.0
        self.store = {}
        self.ttls = {}

    def advance(self, seconds):
        self.now += seconds

    def _live(self, key):
        item = self.store.get(key)
        if item is None:
            return None
        value, exp = item
        if exp is not None and self.now >= exp:
            del self.store[key]
            return None
        return value

    def set_value(self, key, value, expires_in_sec=None, **k):
        self.ttls[key] = expires_in_sec
        self.store[key] = (value, None if expires_in_sec is None else self.now + expires_in_sec)

    def get_value(self, key, **k):
        return self._live(key)

    def delete_key(self, key):
        self.store.pop(key, None)

    def set(self, key, value, ex=None, nx=False, **k):
        if nx and self._live(key) is not None:
            return None
        self.store[key] = (value, None if ex is None else self.now + ex)
        return True

    def get(self, key):
        return self._live(key)

    def delete(self, key):
        self.store.pop(key, None)


class FakeServer:
    """Stand-in for an MCP Server doc. Password fields are plain attributes read via get_password."""

    def __init__(self, name="srv", **kw):
        self.name = name
        self.server_url = MCP_URL
        self.auth_type = "oauth"
        self.enabled = 1
        self.custom_headers = []
        self.oauth_status = "Not Connected"
        self.oauth_token_expires_at = None
        for field in ("oauth_client_id", "oauth_client_secret", "oauth_authorization_endpoint", "oauth_token_endpoint",
                      "oauth_registration_endpoint", "oauth_scope", "oauth_redirect_uri", "oauth_extra_authorize_params",
                      "oauth_metadata_json", "oauth_access_token", "oauth_refresh_token", "oauth_authorization_server",
                      "oauth_client_registration_method"):
            setattr(self, field, "")
        self.saves = 0
        self.__dict__.update(kw)

    def get_password(self, field, raise_exception=True):
        value = getattr(self, field, None)
        if value:
            return value
        if raise_exception:
            raise ValidationErr(f"Password not found for MCP Server {self.name} {field}")
        return None

    def save(self, ignore_permissions=False):
        self.saves += 1


class Env:
    def __init__(self, monkeypatch):
        self.mp = monkeypatch
        self.dns = FakeDNS()
        self.net = FakeNet(self.dns)
        self.cache = FakeCache()
        self.servers = {}
        self.errors = []
        self.attrs = {}  # dotted path -> callable for frappe.get_attr
        self.commits = 0
        self.allow_write = True
        self.site_url = "https://huf.example.com"
        self.conf = {"host_name": "https://huf.example.com"}  # site_config; host_name is the public host
        self.session = SimpleNamespace(user="alice@example.com")
        self.local = SimpleNamespace(site="huf.example.com")
        self.clock = datetime(2026, 1, 1, 12, 0, 0)
        self.frappe = self._build_frappe()
        self._install()

    def _build_frappe(self):
        env = self

        def throw(msg, exc=None, *a, **k):
            raise (exc or ValidationErr)(msg)

        def get_doc(doctype, name=None):
            if name not in env.servers:
                raise DoesNotExist(name)
            return env.servers[name]

        def get_all(doctype, filters=None, fields=None, **k):
            rows = [s for s in env.servers.values() if all(getattr(s, f, None) == v for f, v in (filters or {}).items())]
            return [SimpleNamespace(name=s.name, oauth_token_expires_at=s.oauth_token_expires_at) for s in rows]

        def log_error(title=None, message=None, **k):
            env.errors.append((title, message))

        def db_commit():
            env.commits += 1

        return SimpleNamespace(
            PermissionError=PermissionErr, AuthenticationError=AuthErr, DoesNotExistError=DoesNotExist,
            ValidationError=ValidationErr, whitelist=lambda *a, **k: (lambda fn: fn),
            only_for=lambda *a, **k: None, throw=throw, get_doc=get_doc, get_all=get_all, log_error=log_error,
            get_traceback=lambda *a, **k: "", has_permission=lambda *a, **k: env.allow_write,
            cache=lambda: env.cache, logger=lambda *a, **k: logging.getLogger("huf-fake"),
            session=self.session, local=self.local, conf=env.conf,
            db=SimpleNamespace(commit=db_commit, get_value=lambda dt, n, f: getattr(env.servers[n], f, None)),
            utils=SimpleNamespace(get_url=lambda: env.site_url, now_datetime=lambda: env.clock),
            form_dict={}, get_attr=lambda path: env.attrs[path],
        )

    def _install(self):
        import huf.ai.mcp_connection_resolver as resolver
        import huf.ai.mcp_oauth as oauth
        import huf.ai.mcp_support.ema as ema
        import huf.ai.mcp_support.oauth_security as security

        for mod in (resolver, oauth, ema):
            self.mp.setattr(mod, "frappe", self.frappe)
        self.mp.setattr(oauth, "now_datetime", lambda: self.clock)
        self.mp.setattr(oauth, "add_to_date", lambda d, seconds=0, minutes=0, **k: d + timedelta(seconds=seconds, minutes=minutes))
        self.mp.setattr(security, "_send", self.net.send)
        self.mp.setattr(requests, "get", self.net.get)
        self.mp.setattr(requests, "post", self.net.post)
        self.mp.setattr(socket, "getaddrinfo", self.dns)

        def boom(*a, **k):
            raise AssertionError("real network access attempted")

        self.mp.setattr(socket, "create_connection", boom)
        self.mp.setattr(socket.socket, "connect", boom)

    def add_server(self, **kw):
        server = FakeServer(**kw)
        self.servers[server.name] = server
        return server

    def world(self, *, header=True, scopes=("a", "b"), as_scopes=("a", "b", "c", "d"), dcr=True, token_status=200):
        """A conventional MCP resource + authorization server. Returns the mutable metadata bodies."""
        w = SimpleNamespace()
        w.prm = {"resource": MCP_URL, "authorization_servers": [AS_URL], "scopes_supported": list(scopes)}
        w.asm = {
            "issuer": AS_URL, "authorization_endpoint": f"{AS_URL}/authorize", "token_endpoint": f"{AS_URL}/token",
            "registration_endpoint": f"{AS_URL}/register", "scopes_supported": list(as_scopes),
            "code_challenge_methods_supported": ["S256"], "grant_types_supported": ["authorization_code", "refresh_token"],
        }
        w.dcr_response = {"client_id": "dcr-client", "client_secret": "DCR-SECRET-xyz", "registration_access_token": "RAT-xyz",
                          "redirect_uris": [CALLBACK]}
        w.token_body = {"access_token": "AT1", "refresh_token": "RT1", "expires_in": 3600, "token_type": "Bearer"}
        challenge = f'Bearer resource_metadata="{PRM_URL}"' if header else 'Bearer realm="mcp"'
        self.net.route("GET", MCP_URL, status=401, headers={"WWW-Authenticate": challenge})
        self.net.route("GET", PRM_URL, w.prm)
        self.net.route("GET", f"{AS_URL}/.well-known/oauth-authorization-server", w.asm)
        if dcr:
            self.net.route("POST", f"{AS_URL}/register", w.dcr_response, status=201)
        self.net.route("POST", f"{AS_URL}/token", w.token_body, status=token_status)
        return w
