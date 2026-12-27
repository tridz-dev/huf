"""Find a gateway's message templates without knowing which app stores them.

Core readers (flow preflight, the outbound send guard, the human reply API) ask here. An app or feature module that
holds templates registers a provider in its ``hooks.py``::

    huf_template_lookup = ["my_app.templates.provider"]

The dotted path names a module or an object with:

* ``find_template(gateway, name, language=None) -> dict | None``: the template a send on ``gateway`` with this
  name (and language) would use. ``name`` may also be the provider's own record id (``ref``). Raise
  :class:`TemplateAmbiguous` when the name exists in several languages and none was given.
* ``list_templates(gateway, status=None, name=None) -> list[dict]``

A provider answers None / ``[]`` for a gateway it does not serve. Every template is a plain dict in the neutral shape
of :data:`FIELDS`; :func:`normalise` fills defaults and drops unknown keys. ``status`` and ``category`` are upper
case. ``blocked`` is true when a live state (a webhook, a sync) contradicts ``status``, so a send must refuse.
``parameters`` says what a send has to fill:

* ``body``: ``[{"name": str} | {"index": int}]`` with an optional ``sample``
* ``header``: None or ``{"type": "TEXT"|"IMAGE"|"VIDEO"|"DOCUMENT"|"LOCATION", "required": bool, "default_link": str|None}``
* ``buttons``: ``[{"index": int, "sub_type": "url"|"copy_code"|"quick_reply", "required": bool, "label": str}]``
* ``carousel``: true when the template is a carousel (its cards are not described here)

``extra`` holds provider-specific details (for example a stored header text); core never relies on its keys.
"""

from __future__ import annotations

import copy
import importlib
from typing import Any

import frappe

HOOK = "huf_template_lookup"

FIELDS: dict[str, Any] = {
	"provider": "",
	"channel": "",
	"gateway": "",
	"name": "",
	"language": "",
	"ref": "",
	"status": "",
	"category": "",
	"blocked": False,
	"body": "",
	"parameter_format": "POSITIONAL",
	"parameters": {"body": [], "header": None, "buttons": [], "carousel": False},
	"extra": {},
}


class TemplateAmbiguous(Exception):
	"""The name exists in several languages and the caller gave none."""

	def __init__(self, name: str, languages: list[str] | None = None):
		self.name = name
		self.languages = sorted(set(languages or []))
		super().__init__(f"Template '{name}' exists in several languages; pass a language.")


def resolve_plugin(path: str) -> Any:
	"""A hook value names a module (``a.b.mod``) or an attribute of one (``a.b.mod.obj``)."""
	try:
		return importlib.import_module(path)
	except ModuleNotFoundError as exc:
		if exc.name != path:
			raise
	return frappe.get_attr(path)


def providers() -> list[Any]:
	paths = frappe.get_hooks(HOOK) or []
	paths = [paths] if isinstance(paths, str) else paths
	seen: list[str] = []
	for path in paths:
		if path not in seen:
			seen.append(path)
	return [resolve_plugin(p) for p in seen]


def normalise(item: dict[str, Any]) -> dict[str, Any]:
	out = copy.deepcopy(FIELDS)
	for key in FIELDS:
		if key in item and item[key] is not None:
			out[key] = item[key]
	params = item.get("parameters") if isinstance(item.get("parameters"), dict) else {}
	out["parameters"] = {**copy.deepcopy(FIELDS["parameters"]), **{k: params[k] for k in FIELDS["parameters"] if k in params}}
	for key in ("status", "category", "parameter_format"):
		out[key] = str(out[key] or "").upper()
	out["channel"] = str(out["channel"] or "").lower()
	out["blocked"] = bool(out["blocked"])
	out["extra"] = dict(out["extra"]) if isinstance(out["extra"], dict) else {}
	return out


def find_template(gateway: str | None, name: str, language: str | None = None) -> dict[str, Any] | None:
	"""The first provider's answer, normalised; None when no provider knows the template.

	A provider error (other than :class:`TemplateAmbiguous`) propagates: a send guard reading this must fail closed.
	"""
	if not gateway or not name:
		return None
	for provider in providers():
		found = provider.find_template(gateway, name, language or None)
		if found:
			return normalise(found)
	return None


def list_templates(gateway: str | None, status: str | None = None, name: str | None = None) -> list[dict[str, Any]]:
	"""Every provider's templates of ``gateway`` (optionally one status / one name), normalised."""
	if not gateway:
		return []
	out: list[dict[str, Any]] = []
	seen: set[tuple[str, str, str, str]] = set()
	for provider in providers():
		for item in provider.list_templates(gateway, status or None, name or None) or []:
			row = normalise(item)
			key = (row["provider"], row["ref"] or row["name"], row["name"], row["language"])
			if key not in seen:
				seen.add(key)
				out.append(row)
	return out


def exists(gateway: str | None, name: str, language: str | None = None) -> bool:
	"""Whether some provider knows the template (a name in several languages counts as known)."""
	try:
		return find_template(gateway, name, language) is not None
	except TemplateAmbiguous:
		return True
