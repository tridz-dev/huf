# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt


"""One error shape for both surfaces: every problem at once, each with a path, a fix and the allowed values."""

from __future__ import annotations

import re
from typing import Any

import frappe

from huf.ai.deskai.contracts import ContractError
from huf.ai.external.capabilities import CapabilityError

MAX_ERRORS = 24
MAX_ALLOWED = 40
STALE_FIX = "Call huf_page_read and repeat with the revision it returns."

_PATH = re.compile(r"^(\(root\)|[a-z_]\w*(?:\[\d+\]|\.\w+)+|[a-z_]+)(?=[:\s])")
_ALLOWED = re.compile(
	r"[;,.]?\s*(?:Valid fields|valid fields|allowed|use one of|options|candidates|available|must be one of)\s*:?\s+(?P<list>[^;]+?)\.?$"
)
_GUESS = re.compile(r"[;.]?\s*[Dd]id you mean ['\"]?([^'\"?]+)['\"]?\?")
# Words an engine message may start with that are parameters, so they work as a path.
_PARAMS = frozenset(
	"app archetype title doctype fields filters group_by date_field title_field search_field sort limit route "
	"primary_action filter_field load_more opens back related link_field spec ops pages bindings actions version op block target section".split()
)
_CODES = (
	(re.compile(r"unknown field|not readable|is unavailable"), "unknown_field"),
	(re.compile(r"unknown (?:key|param)|unrecognized", re.I), "unknown_key"),
	(re.compile(r"missing|is required|needs ", re.I), "missing"),
	(re.compile(r"already used|already uses|already in use"), "conflict"),
	(re.compile(r"do(?:es)? not have|only to Studio apps you"), "permission_denied"),
)


class PageError(CapabilityError):
	"""A refused page call. ``errors`` holds ``{path, code, message, fix?, allowed?}`` rows."""

	def __init__(self, code: str, message: str, errors: list[dict] | None = None, fix: str | None = None):
		super().__init__(code, message)
		self.errors = errors or []
		self.fix = fix

	def payload(self) -> dict[str, Any]:
		out: dict[str, Any] = {"code": self.code, "message": self.message}
		if self.fix:
			out["fix"] = self.fix
		if self.errors:
			out["errors"] = self.errors[:MAX_ERRORS]
			if len(self.errors) > MAX_ERRORS:
				out["more_errors"] = len(self.errors) - MAX_ERRORS
		return out


def row(path: str, code: str, message: str, fix: str | None = None, allowed: list | None = None) -> dict:
	out: dict[str, Any] = {"path": path, "code": code, "message": message}
	if fix:
		out["fix"] = fix
	if allowed:
		out["allowed"] = allowed[:MAX_ALLOWED]
	return out


def parse(text: str, prefix: str = "") -> dict:
	"""Split one engine message into the shared error shape."""
	message, path, allowed, fix = text.strip(), "", None, None
	found = _PATH.match(message)
	if found and (found.group(1) == "(root)" or re.split(r"[.\[]", found.group(1))[0] in _PARAMS):
		path = "" if found.group(1) == "(root)" else found.group(1)
		if message[found.end() :].startswith(":"):
			message = message[found.end() + 1 :].strip()
	code = next((name for pattern, name in _CODES if pattern.search(message)), "invalid_value")
	values = _ALLOWED.search(message)
	if values:
		allowed = [re.sub(r"\s*\(.*\)$", "", v).strip() for v in re.split(r",\s*(?![^()]*\))", values.group("list"))]
		allowed = [v for v in allowed if v]
		message = message[: values.start()].strip()
	guess = _GUESS.search(message)
	if guess:
		fix = f"Use '{guess.group(1)}'."
		message = (message[: guess.start()] + message[guess.end() :]).strip()
	return row(".".join(p for p in (prefix, path) if p) or "spec", code, message, fix, allowed)


def rows(exc: BaseException, prefix: str = "") -> list[dict]:
	"""The problems an engine exception carries, in the shared shape."""
	items = getattr(exc, "errors", None)
	if not isinstance(items, list) or not items:
		items = [str(exc)]
	out = []
	for item in items:
		if isinstance(item, dict):
			path = ".".join(p for p in (prefix, str(item.get("path") or "")) if p) or "spec"
			out.append({**item, "path": path})
		else:
			out.append(parse(str(item), prefix))
	return out


def _plain(exc: BaseException) -> str:
	return re.sub(r"\s+", " ", re.sub(r"<[^>]*>", " ", str(exc))).strip()[:300]


def translate(exc: BaseException) -> CapabilityError:
	"""Any exception of the engine or of Frappe as a refusal that is safe to show to the caller."""
	if isinstance(exc, CapabilityError):
		return exc
	if isinstance(exc, ContractError):
		code = getattr(exc, "code", None)
		if isinstance(code, str) and code != "invalid_spec":
			own = getattr(exc, "fix", None)
			message = str(exc).removesuffix(f" {own}") if own else str(exc)
			return PageError(code, message, fix=STALE_FIX if code in ("stale_revision", "stale_digest") else own)
		items = rows(exc)
		return PageError("invalid_spec", f"{len(items)} problem(s). Fix all of them and call again.", items)
	if isinstance(exc, frappe.TimestampMismatchError):
		return PageError("stale_revision", "The page changed since that revision.", fix=STALE_FIX)
	if isinstance(exc, frappe.PermissionError):
		return PageError("permission_denied", "The user this key belongs to may not do this on the site.")
	if isinstance(exc, frappe.DoesNotExistError):
		return PageError("not_found", "That page, app or DocType was not found.")
	if isinstance(exc, frappe.ValidationError):
		return PageError("refused", _plain(exc) or "The site refused this change.")
	return PageError("execution_failed", "The call failed on the server. Nothing was saved.")
