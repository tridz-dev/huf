# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

# ruff: noqa: TRY003

"""Publishing through MCP: the first call parks an approval, a person decides it in Huf, the second call publishes.

The approval is an ``Agent Tool Confirmation`` under the reserved name ``mcp_capability:@pages.publish``. It keeps
the published-capability prefix on purpose: ``tool_confirmation.mcp_capability.guard_decision`` refuses a decision
from any request that carries an access key or token for exactly that prefix, so the client can never approve its
own request. A real capability key cannot contain "@", so the name cannot collide with one.

The approval is bound to page, revision, draft digest, route, guest access, data exposure, home page, client and credential.
Any later edit changes the revision and the digest, so the approval stops matching.
"""

from __future__ import annotations

import json
import time
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit

import frappe
from frappe.utils import get_datetime, now_datetime

from huf.ai.external import audit
from huf.ai.external.capabilities import CapabilityError, caller_client
from huf.ai.external.invoke import _close_approval, _consume_approval, _park, approval_tool_name
from huf.ai.external.pages import builder, gate
from huf.ai.external.pages.errors import PageError, translate

KEY = "@pages.publish"
DOCTYPES = {"studio": "Studio Page", "builder": "Builder Page"}
_BOUND = ("page", "title", "route", "revision", "digest", "guest_visible", "becomes_home", "replaces_home", "replaces_live", "custom_code", "preview_url")
# What of the exposure an approval is bound to. Never a count or a text with one: new records arrive on their own.
_EXPOSED = ("doctype", "doctypes", "fields", "filter", "all_public", "unknown", "also")
MAX_WAIT = 20
_WAIT_STEP = 1.0
_CAPABILITY = SimpleNamespace(capability_key=KEY)


def adapter(surface: str) -> Any:
	if surface == "builder":
		return builder
	from huf.ai.external.pages import studio_publish

	return studio_publish


def _options(home: bool) -> dict[str, bool]:
	return {"home": True} if home else {}


def _arguments(surface: str, review: dict, home: bool = False) -> dict[str, Any]:
	args = {"surface": surface, **_options(home), **{key: review[key] for key in _BOUND if key in review}}
	exposure = review.get("exposure") or {}
	args["exposure"] = {key: exposure[key] for key in _EXPOSED if key in exposure}
	# A path, not an address: the client and the approver may reach the site under different host names.
	parts = urlsplit(str(args.get("preview_url") or ""))
	args["preview_url"] = parts.path + (f"?{parts.query}" if parts.query else "")
	return json.loads(json.dumps(args, default=str))


def _bind(surface: str, review: dict, context: Any, home: bool) -> dict[str, Any]:
	client = caller_client(context)
	return {
		"capability": KEY,
		"schema_version": 1,
		"target": [DOCTYPES[surface], review["page"]],
		"client": list(client) if client else None,
		"credential": getattr(context, "credential_id", None),
		"arguments": _arguments(surface, review, home),
	}


def _wait(context, approval_id: str, seconds: int) -> None:
	"""Wait until a person decides, holding nothing: each look is its own short transaction without a row lock.

	A waiting call occupies a web worker, so a credential may have one at a time; another call does not wait.
	"""
	from huf.ai.tool_confirmation import DOCTYPE

	slot = frappe.cache.make_key(f"huf:mcp-pages:wait:{context.user}:{getattr(context, 'credential_id', None)}")
	if not frappe.cache.set(slot, "1", ex=MAX_WAIT + 10, nx=True):
		return
	until = time.monotonic() + min(max(int(seconds), 0), MAX_WAIT)
	try:
		while True:
			found = frappe.db.get_value(DOCTYPE, str(approval_id), ["user", "tool", "state"], as_dict=True)
			# Nothing is written yet in this call. Ending the transaction also gives the next look a fresh snapshot.
			frappe.db.commit()  # nosemgrep: huf-no-explicit-frappe-commit
			mine = found and found["user"] == context.user and found["tool"] == approval_tool_name(KEY)
			if not mine or found["state"] != "pending" or time.monotonic() >= until:
				return
			time.sleep(_WAIT_STEP)
	finally:
		frappe.cache.delete(slot)


def publish(
	context, surface: str, page: str, revision: str, approval_id: str | None = None, *, wait_seconds: int = 0,
	home: bool = False,
) -> dict[str, Any]:
	if home and surface != "builder":
		raise PageError("unsupported", "home is for website pages; a Studio app always opens at its own address.")
	if approval_id and wait_seconds:
		_wait(context, approval_id, wait_seconds)
	if approval_id:
		done = _finished(context, surface, page, revision, approval_id, home)
		if done:
			return done
	review = adapter(surface).publish_review(page, revision, **_options(home))
	bound = _bind(surface, review, context, home)
	detail = {"surface": surface, "page": review["page"], "revision": review["revision"], "digest": review["digest"]}
	if not approval_id:
		return _request(context, review, bound, detail)
	try:
		_consume_approval(_CAPABILITY, bound, approval_id, context)
	except CapabilityError as err:
		if err.code == "approval_pending":
			return {"status": "approval_pending", "approval_id": approval_id, "message": err.message}
		audit.emit("approval_rejected", context, capability=KEY, code=err.code, approval=str(approval_id)[:64], **detail)
		raise
	try:
		with gate.atomic():
			result = adapter(surface).publish(review["page"], review["revision"], review["digest"], **_options(home))
	except Exception as exc:  # noqa: BLE001 - reported to the caller, and the approval must be closed
		err = translate(exc)
		if err.code == "execution_failed":
			frappe.log_error(title="huf_page_publish failed")
		_close_approval(approval_id, False, None, err.code)
		raise err from None
	# Closing clears the bound arguments, so what the approval was for is kept with its result.
	used = {"surface": surface, "pages": sorted({page, review["page"]}), "revision": review["revision"], **_options(home)}
	_close_approval(approval_id, True, {"used_for": used, "outcome": result}, None)
	audit.emit("page_publish", context, capability=KEY, approval=approval_id, **detail)
	return {"status": "published", **result}


def _request(context, review: dict, bound: dict, detail: dict) -> dict[str, Any]:
	request = _open_request(context, bound)
	if request is None:
		# ``park`` commits. Nothing else is pending here: this call has only read so far.
		request = _park(_CAPABILITY, bound)
		audit.emit("approval_requested", context, capability=KEY, approval=request["id"], **detail)
	return {
		"status": "approval_required",
		"approval_id": request["id"],
		"expires_at": request.get("expires_at"),
		"route": review["route"],
		"guest_visible": review.get("guest_visible"),
		**({"becomes_home": True} if review.get("becomes_home") else {}),
		"message": "Nothing is published yet. Ask the user to approve it in Huf (MCP servers > Published to "
		"clients > Approvals), then call "
		"huf_page_publish with the same arguments, this approval_id and wait_seconds. Any edit before that voids the approval.",
	}


def _open_request(context, bound: dict) -> dict[str, Any] | None:
	"""The same request still waiting for a decision, so a repeated call does not fill the approvals list."""
	from huf.ai.tool_confirmation import DOCTYPE
	from huf.ai.tool_confirmation.hashing import args_hash, iso_utc

	filters = {
		"user": context.user, "tool": approval_tool_name(KEY), "state": "pending",
		"args_hash": args_hash(bound), "expires_at": (">", now_datetime()),
	}
	found = frappe.db.get_value(DOCTYPE, filters, ["name", "expires_at"], as_dict=True)
	return {"id": found["name"], "expires_at": iso_utc(found["expires_at"])} if found else None


def _finished(context, surface: str, page: str, revision: str, approval_id: str, home: bool) -> dict[str, Any] | None:
	"""The stored outcome when this approval already published exactly this (a client that lost the first answer)."""
	from huf.ai.tool_confirmation import DOCTYPE

	found = frappe.db.get_value(DOCTYPE, str(approval_id), ["user", "tool", "state", "result"], as_dict=True)
	if not found or found["user"] != context.user or found["tool"] != approval_tool_name(KEY) or found["state"] != "executed":
		return None
	stored = json.loads(found["result"] or "{}")
	used, outcome = stored.get("used_for") or {}, stored.get("outcome") or {}
	if used.get("surface") != surface or page not in used.get("pages", []) or used.get("revision") != revision:
		return None
	if home != bool(used.get("home")):
		return None
	if not gate.readable(DOCTYPES[surface], outcome.get("page")):
		return None
	return {"status": "published", "already_done": True, **outcome}


# ------------------------------------------------------------------ the deciding side
def _draft_changed() -> Exception:
	"""The refusal for an edited draft; the code tells it apart from a missing permission."""
	err = frappe.PermissionError("the draft changed since the request")
	err.code = "draft_changed"
	return err


def recheck(confirmation, user: str) -> None:
	"""Approve-time check, run as the approver: same user, feature on, and the draft is still the reviewed one."""
	if user != confirmation.user or user != frappe.session.user:
		raise frappe.PermissionError("only the requesting user may decide")
	if not gate.enabled():
		raise frappe.PermissionError("page authoring is no longer enabled")
	if get_datetime(confirmation.expires_at) <= now_datetime():
		raise frappe.PermissionError("the request expired")
	try:
		asked = json.loads(confirmation.raw_args or "{}")["arguments"]
		surface, home = asked["surface"], bool(asked.get("home"))
		review = adapter(surface).publish_review(asked["page"], asked["revision"], **_options(home))
	except Exception as exc:
		if getattr(exc, "code", None) == "source_not_permitted":
			raise frappe.PermissionError(str(exc)) from exc
		if getattr(exc, "code", None) in ("stale_revision", "stale_digest"):
			raise _draft_changed() from exc
		raise frappe.PermissionError("the page changed or is no longer available to this user") from exc
	if _arguments(surface, review, home) != asked:
		raise _draft_changed()


def _condition(field: str, want: Any) -> str:
	operator, value = want if isinstance(want, list) and len(want) == 2 else ("=", want)
	return f"{field} {operator} {', '.join(map(str, value)) if isinstance(value, list) else value}"


def _data_facts(exposure: dict) -> dict[str, str]:
	"""Card lines for each source of the page, in words: which fields, of which records."""
	facts = {}
	for index, source in enumerate([exposure, *(exposure.get("also") or [])]):
		name = "Data shown" if index == 0 else f"Data shown ({index + 1})"
		if source.get("unknown"):
			facts[name] = "unknown: this page has a hand-written data script; read it first"
		elif source.get("doctypes"):
			facts[name] = ", ".join(source["doctypes"])
		elif source.get("doctype"):
			facts[name] = f"{source['doctype']}: {', '.join(source.get('fields') or [])}"
			filters = [_condition(*item) for item in (source.get("filter") or {}).items()]
			facts[f"{name}, records"] = "every record" if source.get("all_public") else "where " + " and ".join(filters)
	return facts


def build_summary(bound: dict) -> dict[str, Any]:
	"""The approval card: what goes live, where, who will see it, and which data it shows."""
	from huf.ai.external.approval_card import argument_lines

	args = bound.get("arguments") or {}
	client = bound.get("client") or [None, None]
	guest = bool(args.get("guest_visible"))
	home = "yes" if args.get("becomes_home") else None
	if home and args.get("replaces_home"):
		home = f"yes, instead of /{args['replaces_home']}"
	facts = {
		"Page": args.get("title"),
		"Address": args.get("route"),
		"Visible to guests": "yes, to anyone on the internet" if guest else "no, signed-in users only",
		"Replaces the live version": "yes" if args.get("replaces_live") else None,
		"Becomes the home page": home,
		"Contains custom code": "yes, written outside Huf; review it first" if args.get("custom_code") else None,
		"Preview": args.get("preview_url"),
		**_data_facts(args.get("exposure") or {}),
	}
	lines, truncated = argument_lines({key: value for key, value in facts.items() if value not in (None, "", [], {})})
	return {
		"action": f"Publish page: {str(args.get('title') or args.get('page'))[:120]}",
		"recipient_count": None,
		"template": None,
		"channel": "mcp",
		"sample": "\n".join(lines) + ("\n(some details were shortened)" if truncated else ""),
		"capability": KEY,
		"title": "Publish a page",
		"target": " ".join(str(part) for part in bound.get("target") or [] if part) or None,
		"requested_via": client[0],
		"arguments": lines,
		"arguments_truncated": truncated,
		"preview_url": args.get("preview_url"),
		"guest_visible": guest,
	}
