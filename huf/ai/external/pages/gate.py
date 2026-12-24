# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Everything a page tool passes through: site flag, scopes, savepoint, idempotency and creation quota.

Every write runs inside :func:`atomic`. Frappe commits any POST that returns normally, and the MCP dispatcher
turns exceptions into normal responses, so without the savepoint a half-finished create would be committed.
"""

from __future__ import annotations

import json
import uuid
from contextlib import contextmanager
from types import SimpleNamespace

import frappe

from huf.ai.external.invoke import _args_digest, _idem_get, _idem_key, _idem_put
from huf.ai.external.limits import _count
from huf.ai.external.pages.errors import PageError

FLAG = "huf_mcp_page_authoring"
READ, WRITE, PUBLISH = "pages:read", "pages:write", "pages:publish"
SCOPES = (READ, WRITE, PUBLISH)
CREATES_PER_HOUR = 60
IN_PROGRESS_SECONDS = 300
_RUNNING = "running"


def enabled() -> bool:
	return bool(frappe.conf.get(FLAG))


def require_scope(context, scope: str) -> None:
	"""``None`` scopes (an unrestricted OAuth token) may read; writing and publishing need an explicit grant."""
	if not getattr(context, "user", None) or context.user == "Guest":
		raise PageError("permission_denied", "Sign in with a Huf access key first.")
	granted = context.credential_scopes
	if granted is None:
		if scope == READ:
			return
		raise PageError(
			"scope_missing",
			f"This token is not limited to named scopes, so it may only read pages. Use a credential with '{scope}'.",
		)
	missing = [s for s in ("mcp:read", scope) if s not in granted]
	if missing:
		raise PageError("scope_missing", f"This credential lacks the scope(s): {', '.join(missing)}.")


@contextmanager
def atomic():
	"""Undo every database change of the block when anything at all goes wrong in it."""
	name = f"huf_page_{uuid.uuid4().hex[:12]}"
	frappe.db.savepoint(name)
	try:
		yield
	except BaseException:
		try:
			frappe.db.rollback(save_point=name)
		except Exception:  # noqa: BLE001 - the savepoint is gone (something committed): undo what is left
			frappe.db.rollback()
		raise


def readable(doctype: str, page: str | None) -> bool:
	"""Whether the caller may read the page now. Stored answers are checked again before they are repeated."""
	return bool(page and frappe.db.exists(doctype, page) and frappe.has_permission(doctype, "read", doc=page))


def count_create(user: str) -> None:
	if _count(f"huf:mcp-pages:creates:{user}", 3600) > CREATES_PER_HOUR:
		raise PageError("rate_limited", f"At most {CREATES_PER_HOUR} page creations per hour. Try again later.")


class Idempotency:
	"""One create per key, user and credential for 24 hours. A replay returns the first result."""

	def __init__(self, context, tool: str, key: str, arguments: dict):
		self.slot = _idem_key(context, SimpleNamespace(capability_key=f"@pages.{tool}"), key)
		self.digest = _args_digest(arguments)

	def replay(self, doctype: str) -> dict | None:
		"""The stored response, or None after claiming the key for this call."""
		seen = _idem_get(self.slot)
		if seen and seen.get("response") and not frappe.db.exists(doctype, seen["response"].get("page")):
			self.release()  # the page was deleted since: create it again
			seen = None
		if seen and seen.get("args_hash") != self.digest:
			raise PageError(
				"idempotency_conflict",
				"This idempotency_key was used with a different spec.",
				fix="Use a new key for a new page.",
			)
		if seen and seen.get("response"):
			if not readable(doctype, seen["response"].get("page")):
				raise PageError("permission_denied", "The user this key belongs to may no longer read that page.")
			return {**seen["response"], "idempotent_replay": True}
		claim = json.dumps({"args_hash": self.digest, "state": _RUNNING})
		if not frappe.cache.set(self.slot, claim, ex=IN_PROGRESS_SECONDS, nx=True):
			raise PageError("idempotency_in_progress", "A call with this idempotency_key is still running.")
		return None

	def store(self, response: dict) -> None:
		"""Remember the response once the page is really committed; forget the key if it is not."""
		value = {"args_hash": self.digest, "response": response}
		frappe.db.after_commit.add(lambda: _idem_put(self.slot, value))
		frappe.db.after_rollback.add(self.release)

	def release(self) -> None:
		frappe.cache.delete(self.slot)
