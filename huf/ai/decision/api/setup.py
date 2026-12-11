"""Decision Runtime API: setup catalog and deployment health."""

from __future__ import annotations

import time
from typing import Any

import frappe
from frappe import _

from huf.ai.decision.api.common import _json_arg, require_capability
from huf.ai.decision.api.setup_helpers import (
	LOCAL_ADAPTERS,
	_catalog_rows,
	apply_deployment_config,
	ensure_class_family_model,
	ensure_decision_ai_model,
	ensure_decision_deployment,
	ensure_provider,
	friendly_probe_message,
	resolve_auth,
	spec_namespace,
	validate_spec,
)
from huf.ai.decision.ops.deployment_loader import load_chain, invalidate_deployment_chain_cache
from huf.ai.decision.policy import validate_policy_data
from huf.ai.decision.runtime import DecisionRuntime
from huf.ai.decision.service import is_runtime_enabled
from huf.ai.decision.types import (
	DecisionRequest,
	DecisionStatus,
)


@frappe.whitelist()
def get_setup_catalog(detailed: bool | int | str = False):
	"""List catalog entries available for the setup wizard (PLAN.md §3.1).

	Requires ``decision.admin``. Returns only entries for providers that either:
	- Have a key configured on their ``AI Provider`` row, or
	- Use a local backend (no provider authentication required).

	Returns:
		List of dicts, one per available catalog entry:
		``provider_brand, model_name, canonical_model, model_family, model_class,
		wire_protocol, endpoint_path, base_url, provider_ready`` (True if the provider
		has a key, False if local).
	"""
	require_capability("decision.admin")

	if str(detailed).lower() in ("1", "true"):
		return get_setup_overview()

	result = []
	seen = set()

	# Legacy flat view, built from the same rows the wizard uses (catalog.list_catalog()).
	for row in _catalog_rows():
		if not row.get("provider_model_id"):
			continue  # generic templates have no model of their own
		pair = (row["provider_brand"], row["provider_model_id"])
		if pair in seen:
			continue
		seen.add(pair)
		result.append({
			"provider_brand": row["provider_brand"],
			"model_name": row["provider_model_id"],
			"canonical_model": row["label"],
			"model_family": row.get("family"),
			"model_class": row.get("adapter_id"),
			"wire_protocol": row.get("wire_protocol"),
			"endpoint_path": row.get("endpoint_path"),
			"base_url": row.get("default_base_url"),
			"provider_ready": bool(row.get("provider_ready")),
		})

	return sorted(result, key=lambda x: (x["provider_brand"], x["model_name"]))


def _fallback_transports() -> list[dict]:
	return [
		{
			"id": "systemone",
			"label": "System One",
			"default_endpoint_path": "/v1/systemone",
			"available": True,
			"unavailable_reason": None,
			"config_fields": [],
		}
	]


def _transports() -> list[dict]:
	"""Wire protocols from the transport registry; the built-in System One transport until it lands."""
	from dataclasses import asdict

	try:
		from huf.ai.decision.transports.registry import list_transports as _registry_list

		return [asdict(t) for t in _registry_list()]
	except NotImplementedError:
		return _fallback_transports()
	except Exception:  # noqa: BLE001
		frappe.logger("huf").exception("Decision transport registry failed")
		return _fallback_transports()


def _backends() -> list[dict]:
	"""Decision methods (backends) registered by Huf and by installed apps via ``huf_decision_backends``."""
	from huf.ai.decision.registry import discover_backends

	own = frappe.get_hooks("huf_decision_backends", app_name="huf") or {}
	builtin = set(own) if isinstance(own, dict) else set()
	rows = []
	for adapter_id in sorted(discover_backends()):
		rows.append(
			{
				"adapter_id": adapter_id,
				"label": adapter_id.replace("_", " ").title(),
				"source": "builtin" if adapter_id in builtin or adapter_id == "fake" else "hook",
				"local": adapter_id in LOCAL_ADAPTERS,
			}
		)
	return rows


@frappe.whitelist()
def list_transports() -> list[dict]:
	"""Wire protocols that can be chosen for a deployment. Requires ``decision.author``."""
	require_capability("decision.author")
	return _transports()


def get_setup_overview() -> dict:
	"""``{entries, transports, backends}`` for the setup wizard (contract 2.4)."""
	require_capability("decision.admin")
	return {"entries": _catalog_rows(), "transports": _transports(), "backends": _backends()}


@frappe.whitelist(methods=["POST"])
def setup_deployment(
	provider: str | None = None,
	model_name: str | None = None,
	catalog_key: str | None = None,
	custom: dict | str | None = None,
	api_key: str | None = None,
	**kwargs: Any,
) -> dict:
	"""Set up a Decision Deployment idempotently (PLAN.md §3.1 step 3).

	Creates (or reuses) an ``AI Model`` (modality Decision) and the Class/Family/Model
	hierarchy from the catalog entry, creates a ``Decision Deployment``, and runs a test
	probe. If the probe passes, the deployment is enabled; if it fails, it is saved
	disabled with the error.

	Config writes are allowed while the Decision Runtime is Off (no network call is made
	by the write itself); the probe is skipped while Off and the deployment is saved disabled.

	Requires ``decision.admin``.

	Args:
		provider: ``AI Provider`` docname.
		model_name: Catalog model name (e.g. ``"jev-1.13-free"``).
		**kwargs: Reserved for future parameters (ignored for now).

	Returns:
		``{
			"deployment": <Decision Deployment docname>,
			"ai_model": <AI Model docname>,
			"probe": {"status", "latency_ms", "error_code"}
		}``.

	Raises:
		frappe.PermissionError: missing ``decision.admin``.
		frappe.ValidationError: unresolvable provider or catalog entry, missing provider key.
	"""
	from huf.ai.decision import catalog
	from huf.patches.v1.seed_decision_system_one import (
		_seed_classes,
		_seed_families,
		_seed_model,
	)

	require_capability("decision.admin")

	if catalog_key or custom:
		return _setup_generic(catalog_key, custom, provider, api_key)
	if not provider or not model_name:
		frappe.throw(_("Choose a model to set up."))

	# Get the provider row
	provider_doc = frappe.get_doc("AI Provider", provider)
	provider_brand = provider_doc.provider_brand
	if not provider_brand:
		frappe.throw(_("Provider {0} has no brand configured").format(provider))

	# Look up the catalog entry
	entry = catalog.get_entry(provider_brand, model_name)
	if entry is None:
		frappe.throw(
			_("No catalog entry for provider {0} / model {1}").format(provider_brand, model_name)
		)

	# Check that the provider has a key
	if not provider_doc.api_key:
		frappe.throw(_("Provider {0} has no API key. Add one first.").format(provider))

	# Idempotently create/reuse the Class/Family/Model hierarchy
	class_names = _seed_classes()
	family_names = _seed_families(class_names)
	decision_model_name = _seed_model(family_names)

	# Idempotently create/reuse the AI Model row and Deployment for the catalog entry the
	# caller actually picked (the seed patch's helpers are hardwired to the default stack).
	ai_model_name = ensure_decision_ai_model(entry, provider)
	deployment_name = ensure_decision_deployment(entry, decision_model_name, ai_model_name, provider)

	# Run a test probe on the deployment (only when the runtime is On: the probe is a network call)
	if is_runtime_enabled():
		probe_result = test_deployment(deployment_name)
	else:
		probe_result = {"status": "skipped", "latency_ms": 0, "error_code": None}

	# Update the deployment's enabled status based on the probe
	deployment_doc = frappe.get_doc("Decision Deployment", deployment_name)
	if probe_result["status"] == "success":
		deployment_doc.enabled = 1
	else:
		deployment_doc.enabled = 0
	deployment_doc.save(ignore_permissions=True)
	frappe.db.commit()

	return {
		"deployment": deployment_name,
		"ai_model": ai_model_name,
		"probe": probe_result,
	}


def _resolve_spec(catalog_key: str | None, custom: dict | str | None) -> dict:
	"""Merge a catalog entry with the user's overrides into one normalized spec."""
	spec: dict = {}
	if catalog_key:
		match = next((r for r in _catalog_rows() if r["key"] == catalog_key), None)
		if match is None:
			frappe.throw(_("No catalog entry {0}.").format(catalog_key))
		spec = dict(match)
	overrides = _json_arg(custom) or {}
	if not isinstance(overrides, dict):
		frappe.throw(_("The custom settings are not valid."))
	renames = {"base_url": "default_base_url"}
	for key, value in overrides.items():
		if key in ("providers", "provider_ready", "key", "source", "auth", "needs"):
			continue
		if value is None or value == "":
			continue
		spec[renames.get(key, key)] = value
	spec.setdefault("needs", ["api_key"])
	spec.setdefault("auth", resolve_auth(catalog_key, spec["needs"]))
	spec.setdefault("capabilities", {})
	spec.setdefault("provider_brand", "other")
	spec["wire_protocol"] = spec.get("wire_protocol") or ""
	spec["provider_model_id"] = (spec.get("provider_model_id") or "").strip()
	return spec


def _setup_generic(catalog_key, custom, provider, api_key) -> dict:
	"""Idempotently create Model + Family + Deployment for a catalog entry or a custom endpoint."""
	from huf.ai.decision.registry import discover_backends

	spec = _resolve_spec(catalog_key, custom)
	transports = {t["id"]: bool(t["available"]) for t in _transports()}
	has_key = bool(api_key) or bool(provider and frappe.db.get_value("AI Provider", provider, "api_key"))
	if spec_auth_choice := spec.get("auth_choice"):
		if spec_auth_choice not in ("key", "none"):
			frappe.throw(_("The sign-in choice is not valid."))
	problems = validate_spec(spec, transports=transports, adapters=set(discover_backends()), has_key=has_key)
	if problems:
		frappe.throw("<br>".join(_(p) for p in problems), title=_("Check the model settings"))

	provider_name = ensure_provider(spec, provider, api_key)
	decision_model = ensure_class_family_model(spec)
	entry = spec_namespace(spec)
	ai_model = ensure_decision_ai_model(entry, provider_name)
	deployment = ensure_decision_deployment(entry, decision_model, ai_model, provider_name)
	apply_deployment_config(deployment, spec)

	probe = _run_setup_probe(deployment)
	frappe.db.set_value("Decision Deployment", deployment, "enabled", 1 if probe["status"] == "success" else 0)
	frappe.db.commit()
	return {
		"decision_model": decision_model,
		"deployment": deployment,
		"ai_model": ai_model,
		"provider": provider_name,
		"test": probe,
		"probe": probe,
		"runtime_enabled": bool(is_runtime_enabled()),
	}


@frappe.whitelist(methods=["POST"])
def retest_setup(deployment: str) -> dict:
	"""Re-test a deployment from the setup wizard and switch it on when the test passes.

	Requires ``decision.admin``. Same result shape as ``test_deployment`` plus ``message``.
	"""
	require_capability("decision.admin")
	if not frappe.db.exists("Decision Deployment", deployment):
		frappe.throw(_("Deployment {0} was not found.").format(deployment))
	result = _run_setup_probe(deployment)
	if result["status"] == "success":
		frappe.db.set_value("Decision Deployment", deployment, "enabled", 1)
		frappe.db.commit()
	return result


def _run_setup_probe(deployment: str) -> dict:
	"""Probe once; skipped (not failed) while the kill switch is off."""
	if not is_runtime_enabled():
		result = {"status": "skipped", "latency_ms": 0, "error_code": None}
	else:
		result = test_deployment(deployment)
	return {**result, "message": friendly_probe_message(result["status"], result.get("error_code"))}


@frappe.whitelist(methods=["POST"])
def test_deployment(deployment: str) -> dict:
	"""Test a Decision Deployment with one tiny judge probe (PLAN.md §3.3 step 4).

	Sends a minimal judge question through the resolved backend and records the result
	in the deployment's ``health_status`` and ``last_healthcheck`` fields. Requires
	``decision.admin``.

	Args:
		deployment: ``Decision Deployment`` docname (``deployment_key``).

	Returns:
		``{"status", "latency_ms", "error_code"}``:
		- status: "success" or "failed"
		- latency_ms: wall-clock time in milliseconds
		- error_code: ``None`` on success, or a ``DecisionErrorCode.value`` string on failure.
			Never includes the raw provider error or any key material.

	Raises:
		frappe.PermissionError: missing ``decision.admin``.
		frappe.ValidationError: deployment not found.
	"""
	require_capability("decision.admin")

	if not is_runtime_enabled():
		frappe.throw(_("Turn on the Decision Runtime in Agent Settings to run a test call."))

	# Get the deployment to find its model
	deployment_doc = frappe.get_doc("Decision Deployment", deployment)
	decision_model = deployment_doc.decision_model

	started = time.monotonic()

	try:
		# Invalidate the cache to ensure fresh chain load
		invalidate_deployment_chain_cache()

		# Load the deployment chain, pinned to just this deployment
		chain = load_chain(
			decision_model=decision_model,
			pinned_deployment=deployment,
			deadline=time.monotonic() + 5.0,  # 5s timeout for the probe
			bypass_health_filter=True,  # this call IS the health check; a past failure must not block re-testing
		)

		if not chain.candidates:
			# No valid deployment candidate (e.g., no key, transport error)
			error_code = "DEPLOYMENT_UNAVAILABLE"
			status = "failed"
			latency_ms = (time.monotonic() - started) * 1000
		else:
			# Build a minimal judge question for probing
			probe_policy = validate_policy_data(
				{
					"policy_id": "__probe__",
					"questions": [
						{
							"id": "probe",
							"kind": "judge",
							"instructions": "This is a probe question. Return true.",
							"positive_criteria": "Always true.",
							"negative_criteria": "Never applies.",
						}
					],
					"store_state": False,
					# A policy must bind at least one piece of provider-visible state; the
					# probe question doesn't need any, so bind a fixed placeholder.
					"state_bindings": [{"name": "probe_context", "path": "probe"}],
				}
			)

			request = DecisionRequest(
				policy=probe_policy,
				identity=chain.requested_identity,
				surface="admin_test",
				state={"probe": "connection test"},
				candidates=(),
				candidate_source=None,
				candidate_resolver_id=None,
				# modalities left at its dataclass default; None crashes prepare_state.
			)

			# Run through the runtime
			runtime = DecisionRuntime()
			response = runtime.evaluate_deployment_chain(
				request,
				chain,
				deadline=time.monotonic() + 5.0,
			)

			latency_ms = (time.monotonic() - started) * 1000

			if response.status == DecisionStatus.SUCCESS:
				status = "success"
				error_code = None
			else:
				status = "failed"
				error_code = response.error_code

		# Update the deployment's health status
		health_status = "healthy" if status == "success" else "unhealthy"
		frappe.db.set_value(
			"Decision Deployment",
			deployment,
			{
				"health_status": health_status,
				"last_healthcheck": frappe.utils.now_datetime(),
			},
			update_modified=True,
		)
		frappe.db.commit()

		return {
			"status": status,
			"latency_ms": int(latency_ms),
			"error_code": error_code,
			"message": friendly_probe_message(status, error_code),
		}

	except Exception as exc:
		# Log the error but don't leak it to the caller
		frappe.logger("huf").exception(f"Decision deployment {deployment} test failed")
		latency_ms = (time.monotonic() - started) * 1000

		# Mark as unhealthy
		frappe.db.set_value(
			"Decision Deployment",
			deployment,
			{
				"health_status": "unhealthy",
				"last_healthcheck": frappe.utils.now_datetime(),
			},
			update_modified=True,
		)
		frappe.db.commit()

		return {
			"status": "failed",
			"latency_ms": int(latency_ms),
			"error_code": "INTERNAL_ERROR",
			"message": friendly_probe_message("failed", "INTERNAL_ERROR"),
		}
