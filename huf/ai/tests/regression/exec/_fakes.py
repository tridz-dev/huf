"""Fakes shared by the exec regression tests: frappe shim, paramiko-like channel/transport, docker runner."""

import socket
import types

import frappe


class FakeFrappe:
	"""Minimal stand-in for the ``frappe`` module attributes the exec tools touch."""

	PermissionError = frappe.PermissionError
	ValidationError = frappe.ValidationError
	DoesNotExistError = frappe.DoesNotExistError

	def __init__(self, user="agent.user@example.com", docs=None, conf=None):
		self.session = types.SimpleNamespace(user=user)
		self.docs = docs or {}
		self.conf = conf if conf is not None else {}
		self.flags = types.SimpleNamespace(in_test=False)
		self.local = types.SimpleNamespace(site="regression.local")
		self.created = []
		self.errors = []
		self.user_log = []
		self.cache_store = {}
		self.permission_calls = []
		self.denied_docs = set()
		self.denied_doctypes = set()

	def throw(self, msg, exc=None, *args, **kwargs):
		raise (exc or frappe.ValidationError)(msg)

	def get_doc(self, *args, **kwargs):
		if args and isinstance(args[0], dict):
			doc = _Doc(**args[0])
			self.created.append(doc)
			return doc
		key = tuple(args)
		if key not in self.docs:
			raise frappe.DoesNotExistError(str(key))
		return self.docs[key]

	def set_user(self, user):
		self.user_log.append(user)
		self.session.user = user

	def log_error(self, *args, **kwargs):
		self.errors.append((args, kwargs))

	def logger(self, _name=None):
		return types.SimpleNamespace(warning=lambda *a, **k: None, info=lambda *a, **k: None)

	def has_permission(self, doctype, ptype=None, doc=None, user=None):
		self.permission_calls.append((doctype, ptype, doc, user))
		if doctype in self.denied_doctypes:
			return False
		return not (doc is not None and doc in self.denied_docs)

	def cache(self):
		store = self.cache_store

		class _Cache:
			def get_value(self, key):
				return store.get(key)

			def set_value(self, key, value, expires_in_sec=None):
				store[key] = value

			def delete_key(self, key):
				store.pop(key, None)

		return _Cache()


class _Doc(types.SimpleNamespace):
	"""Insertable/savable fake document; ``name`` is assigned on insert."""

	def insert(self, **_kw):
		self.name = getattr(self, "name", None) or f"{getattr(self, 'doctype', 'DOC')}-0001"
		return self

	def save(self, **_kw):
		return self


def conn_doc(name="conn-1", **over):
	vals = dict(name=name, host="10.0.0.5", port=22, enabled=1, host_key_fingerprint="SHA256:pinned",
		host_key_type="ssh-ed25519", auth_method="Password", username="svc")
	vals.update(over)
	doc = types.SimpleNamespace(**vals)
	doc.get_password = lambda field, raise_exception=True: "secret"
	return doc


def agent_doc(name="agent-1", allowed=("conn-1",), allow_ssh=1, profile=None):
	rows = [types.SimpleNamespace(ssh_connection=c) for c in allowed]
	return types.SimpleNamespace(doctype="Agent", name=name, allow_ssh=allow_ssh, ssh_connections=rows,
		execution_profile=profile)


class FakeHostKey:
	def __init__(self, blob=b"host-key-bytes", name="ssh-ed25519"):
		self._blob, self._name = blob, name

	def asbytes(self):
		return self._blob

	def get_name(self):
		return self._name


class FakeChannel:
	"""select()-able channel (socketpair fileno) emitting scripted stdout/stderr chunks."""

	def __init__(self, out=(), err=(), exit_code=None):
		self._a, self._b = socket.socketpair()
		self.closed = False
		self.exec_cmd = None
		self.out, self.err, self._exit = list(out), list(err), exit_code
		if self.out or self.err:
			self._b.send(b"x")

	def fileno(self):
		return self._a.fileno()

	def set_combine_stderr(self, _v):
		pass

	def exec_command(self, cmd):
		self.exec_cmd = cmd

	def recv_ready(self):
		return bool(self.out)

	def recv(self, n):
		return self._take(self.out, n)

	def recv_stderr_ready(self):
		return bool(self.err)

	def recv_stderr(self, n):
		return self._take(self.err, n)

	def _take(self, queue, n):
		if not queue:
			return b""
		chunk = queue.pop(0)
		if len(chunk) > n:
			queue.insert(0, chunk[n:])
			chunk = chunk[:n]
		if not (self.out or self.err):
			try:
				self._a.recv(1)
			except OSError:
				pass
		return chunk

	def exit_status_ready(self):
		return self._exit is not None and not (self.out or self.err)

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
	def __init__(self, channel=None, authenticated=True, key=None):
		self.channel = channel
		self.authenticated = authenticated
		self.key = key or FakeHostKey()
		self.closed = False
		self.auth_calls = []
		self.sessions = []

	def open_session(self, timeout=None):
		self.sessions.append(timeout)
		return self.channel

	def start_client(self, timeout=None):
		pass

	def get_remote_server_key(self):
		return self.key

	def auth_password(self, **kw):
		self.auth_calls.append(("password", kw))

	def auth_publickey(self, **kw):
		self.auth_calls.append(("publickey", kw))

	def is_authenticated(self):
		return self.authenticated

	def close(self):
		self.closed = True
