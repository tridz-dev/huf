"""Idempotent AI Model / Decision Deployment creation for a catalog entry."""

from __future__ import annotations

import re

import frappe
from frappe import _

from huf.ai.decision.api.setup_auth import (  # noqa: F401
	AUTH_MODES,
	_auth_problems,
	ensure_keyless_provider,
	no_key_chosen,
	resolve_auth,
	spec_auth,
)


def ensure_decision_ai_model(entry, provider: str) -> str:
	"""Create or reuse the ``AI Model`` (modality Decision) for a catalog entry on ``provider``.

	``AI Model.model_name`` is globally unique, so an existing row bound to a *different*
	provider cannot be silently reused -- that would route the deployment through the wrong
	provider/key. Raise instead so the admin can resolve it.
	"""
	existing = frappe.db.get_value(
		"AI Model", {"model_name": entry.model_name}, ["name", "provider", "modalities"], as_dict=True
	)
	if existing:
		if existing.provider != provider:
			frappe.throw(
				_("AI Model {0} already exists for provider {1}; it cannot also be set up on {2}.").format(
					entry.model_name, existing.provider, provider
				)
			)
		modalities = [m.strip() for m in (existing.modalities or "").split(",") if m.strip()]
		if "Decision" not in modalities:
			modalities.append("Decision")
			frappe.db.set_value("AI Model", existing.name, "modalities", ", ".join(modalities))
		return existing.name

	doc = frappe.get_doc(
		{
			"doctype": "AI Model",
			"model_name": entry.model_name,
			"provider": provider,
			"modalities": "Decision",
		}
	)
	doc.insert(ignore_permissions=True)
	return doc.name


def ensure_decision_deployment(entry, decision_model: str, ai_model: str, provider: str) -> str:
	"""Create or reuse the ``Decision Deployment`` binding ``decision_model`` to ``ai_model``.

	Reuses any existing deployment for the same (decision_model, ai_model) pair -- which is how
	the seeded OpenCode Zen deployment is picked up when that entry is chosen. A new deployment
	goes to the end of the failover order and only becomes the model's default if none exists.
	"""
	existing = frappe.db.get_value(
		"Decision Deployment", {"decision_model": decision_model, "ai_model": ai_model}, "name"
	)
	if existing:
		return existing

	siblings = frappe.get_all(
		"Decision Deployment",
		filters={"decision_model": decision_model},
		fields=["priority", "is_default_for_model"],
	)
	priority = max([(r.priority or 0) for r in siblings], default=0) + 10
	has_default = any(r.is_default_for_model for r in siblings)

	base_key = frappe.scrub(f"{entry.model_name}-{provider}").replace("_", "-")
	base_key = re.sub(r"[^a-z0-9-]+", "-", base_key).strip("-")
	deployment_key = base_key
	n = 2
	while frappe.db.exists("Decision Deployment", {"deployment_key": deployment_key}):
		deployment_key = f"{base_key}-{n}"
		n += 1

	doc = frappe.get_doc(
		{
			"doctype": "Decision Deployment",
			"deployment_key": deployment_key,
			# Bare canonical model name, matching AI Model's own naming convention
			# (ModelsPage shows model_name alone; provider is its own field/badge, never
			# concatenated into the title). Provider is already a separate column here too.
			"deployment_name": entry.canonical_model,
			"decision_model": decision_model,
			"ai_model": ai_model,
			"provider": provider,
			"provider_model_id": entry.model_name,
			"wire_protocol": entry.wire_protocol,
			"endpoint_path": entry.endpoint_path,
			"priority": priority,
			"is_default_for_model": 0 if has_default else 1,
			"enabled": 0,
		}
	)
	doc.insert(ignore_permissions=True)
	return doc.name


# ---------------------------------------------------------------------------------------------
# Generic model add (catalog key or custom endpoint). Pure helpers first, DB helpers after.
# ---------------------------------------------------------------------------------------------

CAPABILITY_FLAGS = (
	"supports_select",
	"supports_judge",
	"supports_score",
	"supports_parallel_questions",
	"supports_probabilities",
	"supports_confidence",
)

# Semantic adapter -> Decision Model Class key. Adapter-level knowledge only; no vendor names.
ADAPTER_CLASS = {
	"jev_system_one": "system_one",
	"system_one": "system_one",
	"structured_llm": "structured_llm",
	"local_rules": "rules",
	"classifier": "classifier",
	"similarity": "similarity",
}

# Pre-contract catalog entries carry a class label instead of an adapter id.
_LEGACY_CLASS_ADAPTER = {"System One": "jev_system_one"}

# Adapters that never call a provider: no AI Provider, key or endpoint is needed.
LOCAL_ADAPTERS = frozenset({"local_rules", "classifier", "similarity", "fake"})

PROBE_MESSAGES = {
	"DEPLOYMENT_UNAVAILABLE": "Huf could not reach the model. Check the web address, the endpoint path and the API key.",
	"BACKEND_NOT_REGISTERED": "The decision method chosen for this model is not installed on this site.",
	"TIMEOUT": "The model did not answer in time. Try again, or check that the web address is correct.",
	"PROVIDER_AUTH": "The provider rejected the API key. Check the key and try again.",
	"INTERNAL_ERROR": "The test could not finish. Check the details above and try again.",
	"DECISION_PROVIDER_UNAVAILABLE": "The provider could not be reached or refused the request. Check the web address, the endpoint path and the API key.",
	"DECISION_POLICY_INVALID": "The test question was rejected as invalid. Try again, or check the decision method.",
	"DECISION_TIMEOUT": "The model did not answer in time. Try again, or check that the web address is correct.",
}


def friendly_probe_message(status: str, error_code: str | None) -> str:
	"""Plain-language one-liner for a probe result. Never includes provider text or key material."""
	if status == "success":
		return "Connected. The model answered a test question."
	if status == "skipped":
		return (
			"Saved, but not tested: the Decision Runtime is off. Turn it on in Agent Settings, "
			"then use Test connection."
		)
	return PROBE_MESSAGES.get(
		(error_code or "").upper(), "The test failed. Check the connection details and try again."
	)


def slugify(value: str) -> str:
	"""Lowercase, hyphen-separated key safe for Decision Model / Deployment keys."""
	return re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")


def _get(obj, name, default=None):
	if isinstance(obj, dict):
		return obj.get(name, default)
	return getattr(obj, name, default)


def normalize_catalog_entry(entry, *, source: str = "builtin", brand_options: set[str] | None = None) -> dict:
	"""Return one catalog entry (contract CatalogEntry dataclass, dict, or legacy entry) as a plain dict.

	Legacy entries (``provider_brand`` + ``model_name``) are mapped onto the contract shape so
	the UI only ever sees one shape.
	"""
	legacy = _get(entry, "provider_brand") is not None and _get(entry, "key") is None
	if legacy:
		brand = _get(entry, "provider_brand")
		model_name = _get(entry, "model_name")
		model_class = _get(entry, "model_class")
		return {
			"key": f"{brand}/{model_name}",
			"label": _get(entry, "canonical_model") or model_name,
			"vendor": brand,
			"family": _get(entry, "model_family"),
			"adapter_id": _LEGACY_CLASS_ADAPTER.get(model_class, "structured_llm"),
			"wire_protocol": _get(entry, "wire_protocol"),
			"default_base_url": _get(entry, "base_url"),
			"endpoint_path": _get(entry, "endpoint_path") or "",
			"provider_model_id": model_name,
			"capabilities": {},
			"pricing": None,
			"docs_url": None,
			"needs": ["api_key"],
			"auth": "needs_key",
			"source": source,
			"provider_brand": brand,
			"enabled": True,
			"verification": "unverified",
			"notes": None,
		}
	vendor = _get(entry, "vendor") or ""
	brand = slugify(vendor)
	if brand_options is not None and brand not in brand_options:
		brand = "other"
	needs = list(_get(entry, "needs") or ["api_key"])
	return {
		"key": _get(entry, "key"),
		"auth": resolve_auth(_get(entry, "key"), needs),
		"label": _get(entry, "label") or _get(entry, "key"),
		"vendor": vendor,
		"family": _get(entry, "family"),
		"adapter_id": _get(entry, "adapter_id"),
		"wire_protocol": _get(entry, "wire_protocol"),
		"default_base_url": _get(entry, "default_base_url"),
		"endpoint_path": _get(entry, "endpoint_path") or "",
		"provider_model_id": _get(entry, "provider_model_id"),
		"capabilities": dict(_get(entry, "capabilities") or {}),
		"pricing": _get(entry, "pricing"),
		"docs_url": _get(entry, "docs_url"),
		"needs": needs,
		"source": _get(entry, "source") or source,
		"provider_brand": brand,
		"enabled": bool(_get(entry, "enabled", True)),
		"verification": _get(entry, "verification") or "unverified",
		"notes": _get(entry, "notes"),
	}


def custom_template_entries() -> list[dict]:
	"""The generic path: the user supplies address, model id and key. Always offered."""
	base = {
		"vendor": "Custom",
		"family": "Custom",
		"adapter_id": "structured_llm",
		"default_base_url": None,
		"provider_model_id": "",
		"capabilities": {},
		"pricing": None,
		"docs_url": None,
		"needs": ["base_url", "model_id"],
		"auth": "optional",
		"source": "builtin",
		"provider_brand": "other",
		"enabled": True,
		"verification": "unverified",
		"notes": None,
	}
	return [
		{
			**base,
			"key": "custom/system-one",
			"label": "Custom endpoint (System One)",
			"wire_protocol": "systemone",
			"endpoint_path": "/v1/systemone",
		},
		{
			**base,
			"key": "custom/openai-decisions",
			"label": "Custom endpoint (OpenAI Decisions)",
			"wire_protocol": "openai_decisions",
			"endpoint_path": "/v1/decisions",
		},
	]


def validate_spec(spec: dict, *, transports: dict[str, bool], adapters: set[str], has_key: bool) -> list[str]:
	"""Return plain-language problems with a normalized spec (empty list = OK). No DB access."""
	problems: list[str] = []
	adapter = spec.get("adapter_id")
	if not adapter:
		problems.append("Choose how decisions are computed (the decision method).")
	elif adapter not in adapters:
		problems.append(f"The decision method '{adapter}' is not installed on this site.")
	local = adapter in LOCAL_ADAPTERS
	if not local:
		wire = spec.get("wire_protocol")
		if not wire:
			problems.append("Choose a wire protocol.")
		elif wire not in transports:
			problems.append(f"The wire protocol '{wire}' is not installed on this site.")
		elif not transports[wire]:
			problems.append(f"The wire protocol '{wire}' is installed but not available right now.")
		if not (spec.get("provider_model_id") or "").strip():
			problems.append("Enter the model id the provider expects.")
		path = spec.get("endpoint_path") or ""
		if path and not path.startswith("/"):
			problems.append("The endpoint path must start with '/'.")
		if "base_url" in (spec.get("needs") or []) and not (spec.get("default_base_url") or "").strip():
			problems.append("Enter the base URL of the provider.")
		problems.extend(_auth_problems(spec, has_key))
	if not (spec.get("label") or "").strip():
		problems.append("Give the model a name.")
	return problems


def spec_namespace(spec: dict):
	"""Entry-like object accepted by ``ensure_decision_ai_model`` / ``ensure_decision_deployment``."""
	from types import SimpleNamespace

	return SimpleNamespace(
		model_name=spec["provider_model_id"] or slugify(spec["label"]),
		canonical_model=spec["label"],
		wire_protocol=spec["wire_protocol"] or "systemone",
		endpoint_path=spec.get("endpoint_path") or "",
	)


def _get_or_create_named(doctype: str, key_field: str, key: str, values: dict) -> str:
	existing = frappe.db.exists(doctype, {key_field: key})
	if existing:
		return existing if isinstance(existing, str) else key
	doc = frappe.get_doc({"doctype": doctype, key_field: key, **values})
	doc.insert(ignore_permissions=True)
	return doc.name


def ensure_class_family_model(spec: dict) -> str:
	"""Create or reuse Decision Model Class, Family and Model for a spec. Returns the Decision Model name."""
	import json

	class_key = ADAPTER_CLASS.get(spec["adapter_id"], "structured_llm")
	class_name = _get_or_create_named(
		"Decision Model Class",
		"class_key",
		class_key,
		{"class_name": class_key.replace("_", " ").title(), "enabled": 1},
	)
	caps = spec.get("capabilities") or {}
	family_label = spec.get("family") or spec["label"]
	family_key = slugify(family_label).replace("-", "_")
	family = _get_or_create_named(
		"Decision Model Family",
		"family_key",
		family_key,
		{
			"family_name": family_label,
			"adapter_id": spec["adapter_id"],
			"model_class": class_name,
			"enabled": 1,
			"default_capabilities_json": json.dumps(
				{
					"parallel_questions": bool(caps.get("supports_parallel_questions", True)),
					"probabilities": bool(caps.get("supports_probabilities", False)),
					"confidence": bool(caps.get("supports_confidence", False)),
				}
			),
		},
	)
	return _get_or_create_named(
		"Decision Model",
		"model_key",
		slugify(spec["provider_model_id"] or spec["label"]),
		{
			"model_name": spec["label"],
			"family": family,
			"canonical_version": spec["provider_model_id"] or "1",
			"display_name": spec["label"],
			"enabled": 1,
		},
	)


def ensure_provider(spec: dict, provider: str | None, api_key: str | None) -> str | None:
	"""Reuse ``provider`` (optionally storing a new key on it) or create one for the spec.

	The key goes only into the AI Provider password field and is never returned or logged.
	Local adapters need no provider; ``None`` is returned for them.
	"""
	if spec["adapter_id"] in LOCAL_ADAPTERS:
		return provider or _ensure_local_provider()
	if no_key_chosen(spec):
		return ensure_keyless_provider(spec)
	if provider:
		doc = frappe.get_doc("AI Provider", provider)
		changed = False
		if api_key:
			doc.api_key = api_key
			changed = True
		if spec.get("default_base_url") and not doc.api_base_url:
			doc.api_base_url = spec["default_base_url"]
			changed = True
		if changed:
			doc.save(ignore_permissions=True)
		return doc.name
	name = (re.sub(r"[^A-Za-z0-9]+", "", spec["label"]) or "Decision")[:50] + "Provider"
	if frappe.db.exists("AI Provider", {"provider_name": name}):
		doc = frappe.get_doc("AI Provider", name)
		if api_key:
			doc.api_key = api_key
			doc.save(ignore_permissions=True)
		return doc.name
	doc = frappe.get_doc(
		{
			"doctype": "AI Provider",
			"provider_name": name,
			"provider_brand": spec.get("provider_brand") or "other",
			"api_key": api_key or "",
			"api_base_url": spec.get("default_base_url") or "",
		}
	)
	doc.insert(ignore_permissions=True)
	return doc.name


LOCAL_PROVIDER_NAME = "HufLocalDecision"


def _ensure_local_provider() -> str:
	"""Placeholder AI Provider for backends that never leave Huf (the failover chain still joins on one)."""
	if frappe.db.exists("AI Provider", LOCAL_PROVIDER_NAME):
		return LOCAL_PROVIDER_NAME
	doc = frappe.get_doc(
		{
			"doctype": "AI Provider",
			"provider_name": LOCAL_PROVIDER_NAME,
			"provider_brand": "other",
			"is_local_llm": 1,
			"api_key": "not-needed",
			"api_base_url": "http://localhost",
		}
	)
	doc.flags.ignore_validate = True
	doc.insert(ignore_permissions=True)
	return doc.name


def apply_deployment_config(deployment: str, spec: dict) -> None:
	"""Write the user's wire/endpoint/capability choices onto an (existing or new) deployment."""
	import json

	values = {
		"wire_protocol": spec["wire_protocol"] or "systemone",
		"endpoint_path": spec.get("endpoint_path") or "",
	}
	caps = spec.get("capabilities") or {}
	for flag in CAPABILITY_FLAGS:
		if flag in caps:
			values[flag] = 1 if caps[flag] else 0
	family_adapter = frappe.db.get_value(
		"Decision Model Family",
		frappe.db.get_value(
			"Decision Model",
			frappe.db.get_value("Decision Deployment", deployment, "decision_model"),
			"family",
		),
		"adapter_id",
	)
	if spec["adapter_id"] != family_adapter:
		values["adapter_override"] = spec["adapter_id"]
	pricing = spec.get("pricing")
	if pricing:
		values["pricing_override"] = json.dumps(pricing)
		if pricing.get("input_per_million") is not None:
			values["input_price_per_million"] = pricing["input_per_million"]
		if pricing.get("output_per_million") is not None:
			values["output_price_per_million"] = pricing["output_per_million"]
	if spec.get("default_base_url") and frappe.get_meta("Decision Deployment").has_field("base_url_override"):
		values["base_url_override"] = spec["default_base_url"]
	frappe.db.set_value("Decision Deployment", deployment, values)


# ---- catalog / transport / backend listing (reads L8 registries, falls back to built-ins) ----


def _brand_options() -> set[str]:
	field = frappe.get_meta("AI Provider").get_field("provider_brand")
	return {o.strip() for o in (field.options or "").split("\n") if o.strip()}


def _catalog_rows() -> list[dict]:
	"""Every catalog entry as one dict shape: contract ``list_catalog()`` when present, else the legacy table."""
	from huf.ai.decision import catalog

	brands = _brand_options()
	rows = [normalize_catalog_entry(e, brand_options=brands) for e in catalog.list_catalog()]
	have = {r["key"] for r in rows}
	rows.extend(r for r in custom_template_entries() if r["key"] not in have)
	for row in rows:
		keys = frappe.get_all(
			"AI Provider",
			filters={"provider_brand": row["provider_brand"]},
			fields=["name", "api_key", "is_local_llm"],
			limit_page_length=50,
		)
		# A keyless local provider keeps a stand-in key; it is not a saved key.
		row["provider_ready"] = any(k.get("api_key") and not k.get("is_local_llm") for k in keys)
		row["providers"] = [k["name"] for k in keys]
	return rows
