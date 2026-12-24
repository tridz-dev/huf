"""Whitelisted Connect API for HUF Inference (System Manager only)."""

from __future__ import annotations

import frappe

from huf.ai.huf_inference.client import DEFAULT_BASE_URL, HufInferenceClient, HufInferenceError
from huf.ai.huf_inference.headers import BRAND
from huf.ai.huf_inference.models_sync import PROVIDER, sync_models

ROLE = "System Manager"


def _check_permission() -> None:
	frappe.only_for(ROLE)


def _fail(exc: HufInferenceError):
	frappe.throw(exc.message, title=exc.code)


def _provider_doc():
	if frappe.db.exists("AI Provider", PROVIDER):
		return frappe.get_doc("AI Provider", PROVIDER)
	return None


def _client(authed: bool = True) -> HufInferenceClient:
	doc = _provider_doc()
	base = (doc.api_base_url if doc else None) or DEFAULT_BASE_URL
	key = doc.get_password("api_key", raise_exception=False) if (doc and authed) else None
	return HufInferenceClient(key=key, base_url=base)


@frappe.whitelist(methods=["POST"])
def request_otp(email: str) -> dict:
	_check_permission()
	try:
		_client(authed=False).request_otp(email)
	except HufInferenceError as exc:
		_fail(exc)
	return {"sent": True}


def _provision_hub() -> None:
	"""Point an unconfigured Hub Orchestrator at the new models.

	The AI Provider on_update hook fires on insert, before the models are synced, so it finds
	no model to assign; run the same provisioning once the catalogue is in.
	"""
	try:
		from huf.ai.app_seeding.hub_orchestrator import provision_hub_orchestrator

		provision_hub_orchestrator()
	except Exception:
		frappe.log_error(title="HUF Inference", message=frappe.get_traceback())


@frappe.whitelist(methods=["POST"])
def verify_and_connect(email: str, code: str) -> dict:
	_check_permission()
	import huf

	client = _client(authed=False)
	try:
		result = client.verify_otp(
			email,
			code,
			installation_name=frappe.local.site,
			huf_version=huf.__version__,
			installation_url=frappe.utils.get_url(),
		)
		key = result["key"]
		doc = _provider_doc() or frappe.new_doc("AI Provider")
		doc.update(
			{
				"provider_name": PROVIDER,
				"provider_brand": BRAND,
				"api_base_url": client.base_url,
				"provider_mode": "API",
				"billing_mode": "API",
				"api_key": key,
			}
		)
		doc.save(ignore_permissions=True) if doc.get("name") else doc.insert(ignore_permissions=True)
		synced = sync_models(HufInferenceClient(key=key, base_url=client.base_url))
	except HufInferenceError as exc:
		_fail(exc)
	_provision_hub()
	return {"connected": True, "models": len(synced["created"]) + len(synced["updated"]) + len(synced["enabled"])}


@frappe.whitelist()
def get_balance() -> dict:
	_check_permission()
	client = _client()
	if not client.key:
		# Not set up yet is a routine state, not an error.
		return {"connected": False}
	try:
		return client.get_balance()
	except HufInferenceError as exc:
		_fail(exc)


@frappe.whitelist()
def get_recharge_terms() -> dict:
	"""The gateway's current recharge fee terms. Unauthenticated upstream, so it works before the wallet is connected."""
	_check_permission()
	try:
		return _client(authed=False).get_recharge_terms()
	except HufInferenceError as exc:
		_fail(exc)


@frappe.whitelist(methods=["POST"])
def get_recharge_link(amount_usd) -> dict:
	_check_permission()
	try:
		return _client().create_recharge_link(amount_usd)
	except HufInferenceError as exc:
		_fail(exc)


@frappe.whitelist(methods=["POST"])
def create_recharge_order(amount_usd) -> dict:
	_check_permission()
	try:
		return _client().create_recharge_order(amount_usd)
	except HufInferenceError as exc:
		_fail(exc)


@frappe.whitelist(methods=["POST"])
def complete_mock_payment(order_id) -> dict:
	_check_permission()
	try:
		return _client().complete_mock_payment(order_id)
	except HufInferenceError as exc:
		_fail(exc)


@frappe.whitelist()
def get_payments() -> dict:
	_check_permission()
	try:
		return _client().get_payments()
	except HufInferenceError as exc:
		_fail(exc)


@frappe.whitelist()
def get_usage(from_: str | None = None, to: str | None = None, group_by: str | None = None) -> dict:
	_check_permission()
	try:
		return _client().get_usage(from_, to, group_by)
	except HufInferenceError as exc:
		_fail(exc)


@frappe.whitelist(methods=["POST"])
def disconnect() -> dict:
	"""Clear the stored key; the provider row and synced models stay."""
	_check_permission()
	doc = _provider_doc()
	if doc:
		doc.api_key = ""
		doc.save(ignore_permissions=True)
	return {"connected": False}
