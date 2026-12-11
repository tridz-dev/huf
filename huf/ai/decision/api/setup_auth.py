"""Auth mode of a catalog entry and the provider used when no key is needed."""

from __future__ import annotations

import re

import frappe

AUTH_MODES = ("needs_key", "optional", "none")


def resolve_auth(key: str | None, needs: list[str]) -> str:
	"""Auth mode of a catalog entry: declared in the built-in catalog, else derived from ``needs``."""
	from huf.ai.decision.catalog.builtin import AUTH_MODES as DECLARED

	if key in DECLARED:
		return DECLARED[key]
	return "needs_key" if "api_key" in needs else "none"


def spec_auth(spec: dict) -> str:
	"""Effective auth mode of a spec: the entry's declared mode, else derived from ``needs``."""
	declared = spec.get("auth")
	if declared in AUTH_MODES:
		return declared
	return "needs_key" if "api_key" in (spec.get("needs") or ["api_key"]) else "none"


def no_key_chosen(spec: dict) -> bool:
	"""True when the endpoint does not use a key and no key may be stored for it."""
	mode = spec_auth(spec)
	return mode == "none" or (mode == "optional" and spec.get("auth_choice") == "none")


def _auth_problems(spec: dict, has_key: bool) -> list[str]:
	mode = spec_auth(spec)
	if mode == "none":
		return []
	if mode == "optional":
		choice = spec.get("auth_choice")
		if choice == "none":
			return []
		if choice != "key":
			return ["Choose how Huf signs in: add an API key, or say no key is needed."]
	if not has_key:
		return ["Add an API key, or pick a provider that already has one."]
	return []


def ensure_keyless_provider(spec: dict) -> str:
	"""A provider that stores no key, for self-hosted endpoints. Never reuses a provider that holds a key."""
	name = (re.sub(r"[^A-Za-z0-9]+", "", spec["label"]) or "Decision")[:44] + "NoKeyProvider"
	if frappe.db.exists("AI Provider", {"provider_name": name}):
		return frappe.get_doc("AI Provider", name).name
	doc = frappe.get_doc(
		{
			"doctype": "AI Provider",
			"provider_name": name,
			"provider_brand": spec.get("provider_brand") or "other",
			"is_local_llm": 1,
			"api_base_url": spec.get("default_base_url") or "http://localhost",
		}
	)
	doc.insert(ignore_permissions=True)
	return doc.name
