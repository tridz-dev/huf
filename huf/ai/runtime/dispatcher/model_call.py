"""Runner model proxy: provider invocation (non-streaming and SSE streaming).

Every provider error is reduced to a sanitised, redacted message and re-raised without its
cause, so neither the HTTP error body nor a traceback can carry the provider key.
"""

from __future__ import annotations

import asyncio
import json

import frappe

from huf.ai.runtime import runners

from . import model_proxy as mp
from . import model_request as mr


class ProviderCallFailed(frappe.ValidationError):
	http_status_code = 502


def _provider_completion(**kwargs):
	"""Non-streaming call through the provider layer's retry wrapper (transient + param fallbacks)."""
	from huf.ai.providers.litellm import _litellm_completion_with_retry

	return asyncio.run(_litellm_completion_with_retry(**kwargs))


def _provider_stream(**kwargs):
	import litellm

	return litellm.completion(stream=True, stream_options={"include_usage": True}, **kwargs)


def _safe_error(p: mp.Prepared, exc: Exception) -> str:
	from huf.ai.providers.unavailable import _sanitize_provider_error_message

	try:
		msg = _sanitize_provider_error_message(
			str(exc), p.kwargs.get("model"), p.provider, getattr(exc, "status_code", None)
		)
	except Exception:  # noqa: BLE001
		msg = "The model provider request failed"
	return mr.redact(msg, [p.secret])


def _fail(p: mp.Prepared, exc: Exception) -> ProviderCallFailed:
	msg = _safe_error(p, exc)
	frappe.logger("huf.runner").warning(
		json.dumps({"action": "model_proxy_error", "run": p.run_id, "model": p.model, "error": msg})
	)
	return ProviderCallFailed(msg)


def model_completion(ctx: runners.AuthContext, run_id: str, lease_token: str, request) -> dict:
	"""One non-streaming completion. Returns message, finish_reason, usage and cost."""
	p = mp.prepare(ctx, run_id, lease_token, request)
	try:
		resp = _provider_completion(**p.kwargs)
	except Exception as exc:  # noqa: BLE001
		raise _fail(p, exc) from None
	message, finish = mr.message_from_response(resp)
	usage = mp.record_usage(p, getattr(resp, "usage", None) or mr._get(resp, "usage"), resp)
	return {"model": p.model, "message": message, "finish_reason": finish, "usage": usage}


def _sse(event: dict) -> bytes:
	return f"data: {json.dumps(event, default=str)}\n\n".encode()


def stream_events(p: mp.Prepared):
	"""Yield SSE frames: ``delta`` events, then one ``done`` (or ``error``). Usage is recorded once,
	also when the client disconnects mid-stream."""
	acc = mr.StreamAssembler()
	recorded = None
	try:
		try:
			for chunk in _provider_stream(**p.kwargs):
				delta = acc.add(chunk)
				if delta:
					yield _sse(delta)
		except GeneratorExit:
			raise
		except Exception as exc:  # noqa: BLE001
			recorded = mp.record_usage(p, acc.usage)
			yield _sse({"type": "error", "error": str(_fail(p, exc))})
			return
		recorded = mp.record_usage(p, acc.usage)
		yield _sse(
			{
				"type": "done",
				"model": p.model,
				"message": acc.message(),
				"finish_reason": acc.finish_reason,
				"usage": recorded,
			}
		)
	finally:
		if recorded is None:
			mp.record_usage(p, acc.usage)


def model_stream(ctx: runners.AuthContext, run_id: str, lease_token: str, request):
	"""Streaming completion as ``text/event-stream``. All checks run before the response starts,
	so auth, lease, model, budget and size failures are ordinary HTTP errors."""
	from werkzeug.wrappers import Response

	p = mp.prepare(ctx, run_id, lease_token, request)
	return Response(
		stream_events(p),
		mimetype="text/event-stream",
		headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
		direct_passthrough=True,
	)
