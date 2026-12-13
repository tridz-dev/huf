"""Scenario-driven mock for the LLM boundary, used ONLY by the chat E2E harness.

Gate: set ``huf_e2e_mock_llm: 1`` in the site config. With the flag absent
(production, normal dev sites) nothing in this module runs: the Frappe hooks
(``before_request`` / ``before_job``) call :func:`install_if_enabled`, which
returns immediately, and the patched callables delegate to the real ones when
the flag is off.

What is mocked
--------------
* ``huf.ai.providers.litellm._litellm_completion_with_retry``: the single
  choke point every chat run, stream, title/summary call and OCR call goes
  through. Everything above it is real: tool loop, tool execution, approval
  parking, realtime events, message/run persistence, artifact extraction.
* ``huf.ai.audio_service._call_stt_provider``: speech to text.

Return objects are real ``litellm`` types (``ModelResponse``,
``ModelResponseStream``), so downstream code is unmodified.

Scenarios
---------
JSON files in ``huf/testing/fixtures/scenarios/``. A scenario is chosen by a
marker ``[[scenario:NAME]]`` anywhere in the latest user message; without a
marker (or with an unknown name) the ``default`` scenario is used, optionally
overridden by site config ``huf_e2e_default_scenario``.

Scenario shape::

    {
        "name": "tool_single",
        "description": "...",
        "chunk_chars": 24,  # streaming delta size (default 24)
        "chunk_delay_ms": 0,  # sleep between stream chunks
        "rounds": [  # one entry per model call inside a run
            {"tool_calls": [{"name": "test_deterministic_add", "arguments": {"numbers": [2, 3, 4]}}]},
            {"text": "The sum is 9."},
        ],
    }

A round is ``{"text": str}``, ``{"tool_calls": [...]}`` (optionally with
``text``), ``{"error": {"class": "RateLimitError", "message": "..."}}`` or any
of the above plus ``"reasoning": str`` and ``"interrupt_after_chars": N``
(stream and non-stream both fail with a connection error after N chars). The
round index is the number of assistant tool-call turns since the latest user
message, so the second model call of a run reads ``rounds[1]``. ``text`` may
contain ``{{user_text}}``, the user message with the marker stripped.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time

import frappe

SCENARIO_MARKER = re.compile(r"\[\[scenario:([A-Za-z0-9_\-]+)\]\]")
SCENARIO_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "fixtures", "scenarios")
DEFAULT_SCENARIO = "default"
_MOCK_ATTR = "_huf_e2e_mock"

_scenario_cache: dict[str, dict] = {}


# --------------------------------------------------------------------------
# Gate + install
# --------------------------------------------------------------------------


def is_enabled() -> bool:
	try:
		return bool(frappe.conf.get("huf_e2e_mock_llm"))
	except Exception:  # noqa: BLE001 - no site context yet
		return False


def install_if_enabled(*_args, **_kwargs) -> None:
	"""Frappe ``before_request`` / ``before_job`` hook. No-op unless the site flag is set."""
	if not is_enabled():
		return
	try:
		install()
	except Exception:  # noqa: BLE001 - a test aid must never break a request or job
		frappe.logger("huf_e2e_mock").exception("mock LLM install failed")


def install() -> None:
	"""Idempotently patch the LLM and STT boundaries in this process."""
	import huf.ai.audio_service as audio_service
	import huf.ai.providers.litellm as litellm_provider

	if not getattr(litellm_provider._litellm_completion_with_retry, _MOCK_ATTR, False):
		real = litellm_provider._litellm_completion_with_retry

		async def mock_completion(**completion_kwargs):
			if not is_enabled():
				return await real(**completion_kwargs)
			return await _mock_completion(**completion_kwargs)

		setattr(mock_completion, _MOCK_ATTR, True)
		mock_completion._huf_real = real
		litellm_provider._litellm_completion_with_retry = mock_completion

	if not getattr(audio_service._call_stt_provider, _MOCK_ATTR, False):
		real_stt = audio_service._call_stt_provider

		def mock_stt(**kwargs):
			if not is_enabled():
				return real_stt(**kwargs)
			return _mock_stt(**kwargs)

		setattr(mock_stt, _MOCK_ATTR, True)
		mock_stt._huf_real = real_stt
		audio_service._call_stt_provider = mock_stt


def uninstall() -> None:
	"""Restore the real callables in this process (used by tests)."""
	import huf.ai.audio_service as audio_service
	import huf.ai.providers.litellm as litellm_provider

	for module, attr in (
		(litellm_provider, "_litellm_completion_with_retry"),
		(audio_service, "_call_stt_provider"),
	):
		current = getattr(module, attr)
		if getattr(current, _MOCK_ATTR, False):
			setattr(module, attr, current._huf_real)


# --------------------------------------------------------------------------
# Scenario loading / selection
# --------------------------------------------------------------------------


def list_scenarios() -> list[str]:
	return sorted(f[:-5] for f in os.listdir(SCENARIO_DIR) if f.endswith(".json"))


def load_scenario(name: str) -> dict:
	if name not in _scenario_cache:
		path = os.path.join(SCENARIO_DIR, f"{name}.json")
		if not os.path.isfile(path):
			return (
				load_scenario(DEFAULT_SCENARIO)
				if name != DEFAULT_SCENARIO
				else {"rounds": [{"text": "Mock reply."}]}
			)
		with open(path, encoding="utf-8") as fh:
			_scenario_cache[name] = json.load(fh)
	return _scenario_cache[name]


def _content_text(content) -> str:
	if isinstance(content, str):
		return content
	if isinstance(content, list):
		parts = []
		for part in content:
			if isinstance(part, dict) and part.get("type") in (None, "text"):
				parts.append(str(part.get("text") or ""))
		return "\n".join(parts)
	return ""


def _last_user_index(messages: list) -> int:
	for i in range(len(messages) - 1, -1, -1):
		if isinstance(messages[i], dict) and messages[i].get("role") == "user":
			return i
	return -1


def _round_index(messages: list, last_user: int) -> int:
	"""Number of assistant tool-call turns after the latest user message."""
	n = 0
	for msg in messages[last_user + 1 :]:
		if isinstance(msg, dict) and msg.get("role") == "assistant" and msg.get("tool_calls"):
			n += 1
	return n


def resolve_request(messages: list) -> tuple[dict, dict, int, str]:
	"""Return (scenario, round, round_index, user_text) for a completion request."""
	last_user = _last_user_index(messages)
	user_text = _content_text(messages[last_user].get("content")) if last_user >= 0 else ""
	match = SCENARIO_MARKER.search(user_text)
	name = match.group(1) if match else (frappe.conf.get("huf_e2e_default_scenario") or DEFAULT_SCENARIO)
	scenario = load_scenario(name)
	rounds = scenario.get("rounds") or [{"text": "Mock reply."}]
	idx = _round_index(messages, last_user)
	rnd = rounds[idx] if idx < len(rounds) else {"text": rounds[-1].get("text") or "Mock reply."}
	clean = SCENARIO_MARKER.sub("", user_text)
	if "Current user message:" in clean:
		clean = clean.split("Current user message:", 1)[1]
	clean = " ".join(clean.split())
	return scenario, rnd, idx, clean


# --------------------------------------------------------------------------
# Response builders (real litellm types)
# --------------------------------------------------------------------------


def _estimate_tokens(obj) -> int:
	try:
		return max(1, len(json.dumps(obj, default=str)) // 4)
	except Exception:  # noqa: BLE001
		return 1


def _usage(messages, text: str, tool_calls: list):
	from litellm.types.utils import Usage

	prompt = _estimate_tokens(messages)
	completion = max(1, (len(text) + sum(len(t["arguments"]) for t in tool_calls)) // 4)
	return Usage(prompt_tokens=prompt, completion_tokens=completion, total_tokens=prompt + completion)


def _tool_calls_for(rnd: dict, scenario_name: str, idx: int, messages: list, user_text: str) -> list[dict]:
	out = []
	seed = hashlib.sha1(
		f"{scenario_name}|{user_text}|{len(messages)}".encode(), usedforsecurity=False
	).hexdigest()[:10]
	for i, tc in enumerate(rnd.get("tool_calls") or []):
		args = tc.get("arguments", {})
		out.append(
			{
				"id": tc.get("id") or f"call_{seed}_{idx}_{i}",
				"name": tc["name"],
				"arguments": args if isinstance(args, str) else json.dumps(args),
			}
		)
	return out


def _render_text(rnd: dict, user_text: str) -> str:
	text = rnd.get("text") or ""
	return text.replace("{{user_text}}", user_text[:200])


def _raise_error(rnd: dict, model: str) -> None:
	import litellm

	err = rnd["error"]
	cls = getattr(litellm, err.get("class", "InternalServerError"), litellm.InternalServerError)
	message = err.get("message") or f"mock provider error ({cls.__name__})"
	provider = err.get("llm_provider", "openai")
	raise cls(message, llm_provider=provider, model=model)


def _raise_interrupt(model: str):
	import litellm

	raise litellm.APIConnectionError(
		message="mock stream interrupted: connection reset by peer", llm_provider="openai", model=model
	)


def _build_response(model: str, messages: list, text: str, tool_calls: list[dict], rnd: dict):
	from litellm.types.utils import ChatCompletionMessageToolCall, Choices, Function, Message, ModelResponse

	limit = rnd.get("interrupt_after_chars")
	if limit is not None and len(text) > limit:
		_raise_interrupt(model)
	message_kwargs = {"content": text or None, "role": "assistant"}
	if tool_calls:
		message_kwargs["tool_calls"] = [
			ChatCompletionMessageToolCall(
				id=tc["id"], type="function", function=Function(name=tc["name"], arguments=tc["arguments"])
			)
			for tc in tool_calls
		]
	if rnd.get("reasoning"):
		message_kwargs["reasoning_content"] = rnd["reasoning"]
	return ModelResponse(
		id=f"chatcmpl-mock-{hashlib.sha1(text.encode(), usedforsecurity=False).hexdigest()[:12]}",
		choices=[
			Choices(
				finish_reason="tool_calls" if tool_calls else "stop",
				index=0,
				message=Message(**message_kwargs),
			)
		],
		model=model,
		usage=_usage(messages, text, tool_calls),
	)


def _chunk_text(text: str, size: int) -> list[str]:
	if not text:
		return []
	pieces = re.findall(r"\S+\s*|\s+", text)
	chunks, cur = [], ""
	for piece in pieces:
		if cur and len(cur) + len(piece) > size:
			chunks.append(cur)
			cur = ""
		cur += piece
	if cur:
		chunks.append(cur)
	return chunks


def _build_stream(model: str, messages: list, text: str, tool_calls: list[dict], rnd: dict, scenario: dict):
	"""Sync generator of ``ModelResponseStream`` chunks (what real litellm streaming yields)."""
	from litellm.types.utils import (
		ChatCompletionDeltaToolCall,
		Delta,
		Function,
		ModelResponseStream,
		StreamingChoices,
		Usage,
	)

	stream_id = f"chatcmpl-mock-{hashlib.sha1(text.encode(), usedforsecurity=False).hexdigest()[:12]}"
	delay = float(scenario.get("chunk_delay_ms", 0)) / 1000.0
	limit = rnd.get("interrupt_after_chars")

	def chunk(delta, finish=None):
		return ModelResponseStream(
			id=stream_id, model=model, choices=[StreamingChoices(delta=delta, finish_reason=finish, index=0)]
		)

	def gen():
		yield chunk(Delta(role="assistant", content=""))
		if rnd.get("reasoning"):
			for piece in _chunk_text(rnd["reasoning"], 40):
				yield chunk(Delta(reasoning_content=piece))
		sent = 0
		for piece in _chunk_text(text, int(scenario.get("chunk_chars", 24))):
			if limit is not None and sent >= limit:
				_raise_interrupt(model)
			sent += len(piece)
			if delay:
				time.sleep(delay)
			yield chunk(Delta(content=piece))
		if limit is not None and sent >= limit:
			_raise_interrupt(model)
		for i, tc in enumerate(tool_calls):
			args = tc["arguments"]
			half = max(1, len(args) // 2)
			yield chunk(
				Delta(
					tool_calls=[
						ChatCompletionDeltaToolCall(
							id=tc["id"],
							index=i,
							type="function",
							function=Function(name=tc["name"], arguments=args[:half]),
						)
					]
				)
			)
			yield chunk(
				Delta(
					tool_calls=[
						ChatCompletionDeltaToolCall(
							id=None,
							index=i,
							type="function",
							function=Function(name=None, arguments=args[half:]),
						)
					]
				)
			)
		yield chunk(Delta(), finish="tool_calls" if tool_calls else "stop")
		usage = _usage(messages, text, tool_calls)
		yield ModelResponseStream(id=stream_id, model=model, choices=[], usage=Usage(**usage.model_dump()))

	return gen()


# --------------------------------------------------------------------------
# The mocked completion + STT
# --------------------------------------------------------------------------


def _is_title_request(messages: list) -> bool:
	text = _content_text(messages[-1].get("content")) if messages else ""
	return "generate a short, concise title" in text


async def _mock_completion(**completion_kwargs):
	model = completion_kwargs.get("model") or "mock-model"
	messages = completion_kwargs.get("messages") or []
	stream = bool(completion_kwargs.get("stream"))

	if not stream and not completion_kwargs.get("tools") and messages and _is_title_request(messages):
		return _build_response(model, messages, "Mock Conversation Title", [], {})

	scenario, rnd, idx, user_text = resolve_request(messages)
	name = scenario.get("name", DEFAULT_SCENARIO)
	frappe.logger("huf_e2e_mock").info(f"scenario={name} round={idx} stream={stream}")

	if rnd.get("error"):
		_raise_error(rnd, model)

	text = _render_text(rnd, user_text)
	tool_calls = _tool_calls_for(rnd, name, idx, messages, user_text)
	if tool_calls and not completion_kwargs.get("tools"):
		# Tools are off for this request (e.g. per-conversation tools toggle): a real
		# provider cannot call a tool it was not offered, so drop the scripted calls
		# and answer with the scenario's final text instead.
		tool_calls = []
		if not text:
			final = next((r for r in reversed(scenario.get("rounds") or []) if r.get("text")), None)
			text = _render_text(final, user_text) if final else ""
	if stream:
		return _build_stream(model, messages, text, tool_calls, rnd, scenario)
	return _build_response(model, messages, text, tool_calls, rnd)


def _mock_stt(*, provider_name=None, normalized_model=None, api_key=None, file_path=None, language=None, **_):
	base = os.path.basename(file_path or "")
	if "stt_error" in base:
		return {"success": False, "error": "Mock STT provider error"}
	if "stt_empty" in base:
		return ""
	return "This is a mocked voice transcript from the E2E harness."
