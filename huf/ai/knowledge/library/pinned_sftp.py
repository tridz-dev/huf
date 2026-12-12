"""SFTP connection target pinned to a validated IP. The SSH host key is checked by fingerprint
against the enrolled key, so dialling the IP loses no identity checking."""

from __future__ import annotations

from types import SimpleNamespace

from huf.ai.knowledge.library.pinned_ip import resolve_pinned_ip


class _PinnedConnection(SimpleNamespace):
	def get_password(self, *args, **kwargs):
		return self._doc.get_password(*args, **kwargs)

	def __getattr__(self, name):  # anything not overridden comes from the real doc
		return getattr(self._doc, name)


def pin_connection(connection_doc, resolver=None):
	"""Return a view of ``connection_doc`` whose ``host`` is the resolved, validated IP."""
	ip = resolve_pinned_ip(connection_doc.host, int(connection_doc.port or 22), resolver)
	return _PinnedConnection(_doc=connection_doc, host=ip)
