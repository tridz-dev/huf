"""Transport registry (contract 2.1).

Transport ids resolve to import paths only through the ``huf_decision_transports`` hook of
installed apps (plus the built-ins below). Database values are never imported.
"""

from __future__ import annotations

import importlib

from huf.ai.decision.transports.base import DecisionTransport, TransportInfo

_P = "huf.ai.decision.transports."
BUILTIN_TRANSPORTS: dict[str, str] = {
	"systemone": _P + "systemone_http.SystemOneTransport",
	"openai_decisions": _P + "openai_decisions_http.OpenAIDecisionsTransport",
	"litellm_proxy_systemone": _P + "litellm_proxy.LiteLLMProxySystemOneTransport",
	"litellm_proxy_decisions": _P + "litellm_proxy.LiteLLMProxyDecisionsTransport",
	"litellm_sdk": _P + "litellm_sdk.LiteLLMSDKTransport",
}

#: Ids that are recognised but have no transport.
RESERVED_TRANSPORTS: dict[str, str] = {
	"openai_chat_json": "No transport: no vendor exposes System One over a chat wire",
}


def discover_transports() -> dict[str, str]:
	"""Merge built-ins and the ``huf_decision_transports`` hook of installed apps.

	Built-ins and earlier apps win; an app cannot override an existing id.
	"""
	registered = dict(BUILTIN_TRANSPORTS)
	try:
		import frappe

		apps = frappe.get_installed_apps()
	except Exception:
		return registered
	for app in apps:
		try:
			entries = frappe.get_hooks("huf_decision_transports", app_name=app) or {}
		except Exception:
			continue
		if isinstance(entries, dict):
			items = list(entries.items())
		elif isinstance(entries, list):
			items = [pair for entry in entries if isinstance(entry, dict) for pair in entry.items()]
		else:
			continue
		for transport_id, declared in items:
			paths = [declared] if isinstance(declared, str) else declared
			if not transport_id or not paths or not isinstance(paths[0], str):
				continue
			registered.setdefault(str(transport_id), paths[0])
	return registered


def _load(path: str) -> type:
	module_path, attribute = path.rsplit(".", 1)
	return getattr(importlib.import_module(module_path), attribute)


def _check_contract(cls: type) -> TransportInfo:
	info = cls.info
	if not isinstance(info, TransportInfo):
		raise TypeError("info is not a TransportInfo")
	if not callable(getattr(cls, "from_deployment", None)) or not callable(getattr(cls, "__call__", None)):
		raise TypeError("transport must define from_deployment and __call__")
	return info


def list_transports() -> list[TransportInfo]:
	"""Never raises; broken entries come back with ``available=False``."""
	try:
		paths = discover_transports()
	except Exception:
		paths = dict(BUILTIN_TRANSPORTS)
	result: list[TransportInfo] = []
	for transport_id, path in paths.items():
		try:
			result.append(_check_contract(_load(path)))
		except Exception as exc:
			result.append(TransportInfo(transport_id, transport_id, "", False, f"{type(exc).__name__}", []))
	for transport_id, reason in RESERVED_TRANSPORTS.items():
		result.append(TransportInfo(transport_id, transport_id, "", False, reason, []))
	return sorted(result, key=lambda info: info.id)


def get_transport_class(transport_id: str) -> type[DecisionTransport]:
	"""Resolve a transport class. Raises ``ValueError`` for unknown, reserved or unavailable ids."""
	if transport_id in RESERVED_TRANSPORTS:
		raise ValueError(f"Transport {transport_id!r} is reserved: {RESERVED_TRANSPORTS[transport_id]}")
	path = discover_transports().get(transport_id)
	if not path:
		raise ValueError(f"Unknown decision transport: {transport_id!r}")
	try:
		cls = _load(path)
		info = _check_contract(cls)
	except Exception as exc:
		raise ValueError(f"Decision transport {transport_id!r} could not be loaded ({type(exc).__name__})") from exc
	if not info.available:
		raise ValueError(f"Decision transport {transport_id!r} is unavailable: {info.unavailable_reason}")
	return cls
