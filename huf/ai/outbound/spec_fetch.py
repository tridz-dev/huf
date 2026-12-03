# Copyright (c) 2025, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""SSRF-safe bounded fetch used by spec import (split out of http_handler)."""

from requests.exceptions import RequestException

from huf.ai.outbound.ssrf import _close_response


def fetch_limited_bytes(url, max_bytes, timeout=15):
	"""SSRF-safe GET of ``url`` returning at most ``max_bytes`` of body (for spec import).

	Redirects are not followed and no credentials are attached. Raises ``ValueError`` with a
	user-safe message on SSRF rejection, non-2xx, redirect, timeout or an oversized body.
	"""
	from huf.ai import http_handler  # late lookup: resolve_public_ips/_send are patched on http_handler

	ips, error_msg = http_handler.resolve_public_ips(url)
	if error_msg:
		raise ValueError(error_msg)
	try:
		response = http_handler._send(
			"GET", url, ips, timeout=http_handler._clamp_timeout(timeout), stream=True, allow_redirects=False,
			headers={"Accept": "application/json, application/yaml, text/yaml, */*;q=0.5"},
		)
	except RequestException as e:
		raise ValueError(f"Could not fetch the spec: {type(e).__name__}") from e
	try:
		if response.status_code != 200:
			raise ValueError(f"Spec URL returned HTTP {response.status_code} (redirects are not followed)")
		declared = response.headers.get("Content-Length")
		if declared and declared.isdigit() and int(declared) > max_bytes:
			raise ValueError("Spec is larger than the allowed size")
		chunks, total = [], 0
		for chunk in response.iter_content(chunk_size=16384):
			total += len(chunk)
			if total > max_bytes:
				raise ValueError("Spec is larger than the allowed size")
			chunks.append(chunk)
		return b"".join(chunks)
	except RequestException as e:
		raise ValueError(f"Could not fetch the spec: {type(e).__name__}") from e
	finally:
		_close_response(response)
