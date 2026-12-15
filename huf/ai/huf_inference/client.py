"""HTTP client for the HUF Inference gateway (contract: gateway plan section 6)."""

from __future__ import annotations

import requests

DEFAULT_BASE_URL = "https://inference.huf.ai"
DEFAULT_TIMEOUT = 20


class HufInferenceError(Exception):
	"""Any gateway or transport failure, with the gateway's stable error code."""

	def __init__(self, message: str, code: str = "upstream_error", status: int = 0, retry_after: int | None = None):
		super().__init__(message)
		self.message = message
		self.code = code
		self.status = status
		self.retry_after = retry_after


def _default_code(status: int) -> str:
	return {401: "invalid_key", 402: "insufficient_balance", 404: "model_unavailable", 429: "rate_limited"}.get(
		status, "upstream_error"
	)


def _retry_after(headers) -> int | None:
	try:
		return int(headers.get("Retry-After"))
	except (TypeError, ValueError):
		return None


class HufInferenceClient:
	def __init__(self, key: str | None = None, base_url: str = DEFAULT_BASE_URL, timeout: int = DEFAULT_TIMEOUT):
		self.key = key
		self.base_url = base_url.rstrip("/")
		self.timeout = timeout

	def _request(self, method: str, path: str, *, auth: bool = True, json=None, params=None):
		headers = {}
		if auth:
			if not self.key:
				raise HufInferenceError("HUF Inference is not connected", "invalid_key", 401)
			headers["Authorization"] = f"Bearer {self.key}"
		try:
			resp = requests.request(
				method, f"{self.base_url}{path}", json=json, params=params, headers=headers, timeout=self.timeout
			)
		except requests.RequestException as exc:
			raise HufInferenceError(f"Could not reach HUF Inference: {exc}", "upstream_error") from exc

		if resp.status_code >= 400:
			raise self._error(resp)
		try:
			return resp.json()
		except ValueError:
			return {}

	@staticmethod
	def _error(resp) -> HufInferenceError:
		status = resp.status_code
		message, code = f"HUF Inference returned HTTP {status}", _default_code(status)
		try:
			err = (resp.json() or {}).get("error") or {}
			message = err.get("message") or message
			code = err.get("code") or code
		except (ValueError, AttributeError):
			pass
		return HufInferenceError(message, code, status, _retry_after(resp.headers))

	def request_otp(self, email: str) -> None:
		self._request("POST", "/account/otp/request", auth=False, json={"email": email})

	def verify_otp(
		self, email: str, code: str, installation_name: str, huf_version: str, installation_url: str | None = None
	) -> dict:
		payload = {
			"email": email,
			"code": code,
			"installation_name": installation_name,
			"huf_version": huf_version,
		}
		if installation_url:
			payload["installation_url"] = installation_url
		return self._request("POST", "/account/otp/verify", auth=False, json=payload)

	def get_recharge_terms(self) -> dict:
		"""Public fee terms (fee_bps, fee_fixed_micros, min_recharge_micros, gst_bps, fx_inr_per_usd_micros) for the recharge preview."""
		return self._request("GET", "/v1/pricing/recharge", auth=False)

	def get_balance(self) -> dict:
		return self._request("GET", "/account/balance")

	def list_models(self) -> list[dict]:
		return self._request("GET", "/v1/models").get("data", [])

	def get_usage(self, from_: str | None = None, to: str | None = None, group_by: str | None = None) -> dict:
		params = {k: v for k, v in {"from": from_, "to": to, "group_by": group_by}.items() if v}
		return self._request("GET", "/account/usage", params=params)

	def create_recharge_link(self, amount_usd) -> dict:
		return self._request("POST", "/account/recharge/link", json={"amount_usd": amount_usd})

	def create_recharge_order(self, amount_usd) -> dict:
		try:
			return self._request("POST", "/account/recharge/order", json={"amount_usd": amount_usd})
		except HufInferenceError as exc:
			if exc.status == 404:
				raise HufInferenceError("Recharge orders are not supported by this gateway", "not_supported", 404) from exc
			raise

	def complete_mock_payment(self, order_id) -> dict:
		return self._request("POST", "/mock/razorpay/pay", auth=False, json={"order_id": order_id})

	def get_payments(self) -> dict:
		return self._request("GET", "/account/payments")
