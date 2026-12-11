"""Usage capture helpers for streamed completions.

With ``stream_options={"include_usage": True}`` providers send the usage totals in a
trailing chunk (empty ``choices``) AFTER the chunk carrying ``finish_reason``. The tool
round in ``run_stream`` stops reading the stream at the finish chunk, so without draining
that trailer every tool-calling round reported zero usage and cost.
"""

import asyncio
import logging

import litellm

MAX_TRAILER_CHUNKS = 8
logger = logging.getLogger(__name__)


async def completion_retrying_timeout(**completion_kwargs):
	"""One model request, repeated once after a provider read timeout.

	Safe: tools for a round run only after a response arrives, so a request that timed out has
	executed nothing and a repeat cannot duplicate side effects.
	"""
	try:
		return await asyncio.to_thread(litellm.completion, **completion_kwargs)
	except litellm.Timeout as exc:
		logger.warning(f"LiteLLM read timeout: {exc}. Retrying once")
		return await asyncio.to_thread(litellm.completion, **completion_kwargs)


def chunk_usage(chunk):
	"""Return the usage payload of a stream chunk (object or dict), or None."""
	usage = getattr(chunk, "usage", None)
	if not usage and isinstance(chunk, dict):
		usage = chunk.get("usage")
	return usage or None


def drain_trailing_usage(stream, current=None, limit: int = MAX_TRAILER_CHUNKS):
	"""Read the remaining chunks after finish_reason, returning the newest usage seen.

	Never raises: a broken trailer must not fail the round, it only loses usage.
	"""
	usage = current
	try:
		for n, chunk in enumerate(stream):
			found = chunk_usage(chunk)
			if found:
				usage = found
			if n + 1 >= limit:
				break
	except Exception:  # noqa: BLE001
		pass
	return usage
