"""Recorded/mocked HTTP contract tests for Groq, Mistral, Mistral OCR and ElevenLabs.

CODE-TESTED, NOT LIVE-TESTED. No keys for these vendors exist on the test
server, so nothing here calls a real vendor. Each test runs a real Huf helper
(or the exact litellm call Huf builds) against a local HTTP server that:

* records the request Huf sends (method, path, auth header, JSON or multipart body);
* asserts that request against the vendor's documented wire shape;
* returns a response in the vendor's documented response shape.

Request and response shapes were taken from the vendor docs (context7 docs
lookups on 2026-12-08):

* Groq chat completions: POST {base}/openai/v1/chat/completions, JSON body, `choices[].message.content`.
* Groq audio transcriptions: POST {base}/openai/v1/audio/transcriptions, multipart `model`, `file`, `response_format`; response `{"text": ...}`.
* Mistral chat: POST {base}/v1/chat/completions (OpenAI shape).
* Mistral audio transcriptions (Voxtral): POST {base}/v1/audio/transcriptions, multipart `model`, `file`; response `{"language","model","segments","text","usage"}`.
* Mistral OCR: POST {base}/v1/ocr, JSON `{"model","document":{"type":"document_url","document_url":"data:application/pdf;base64,..."}}`; response `{"pages":[{"index","markdown",...}],"model","usage_info"}`.
* Mistral speech: POST {base}/v1/audio/speech, JSON `{"model","input","voice_id","response_format"}`; response `{"audio_data": "<base64>"}`.
* ElevenLabs speech-to-text: POST {base}/v1/speech-to-text, multipart `model_id`, `file`; response `{"language_code","language_probability","text","words"}`.
* ElevenLabs text-to-speech: POST {base}/v1/text-to-speech/{voice_id}, JSON `{"text","model_id"}`, header `xi-api-key`; response is raw audio bytes.

MANUAL-ONLY: CI (server-tests.yml) runs unittest via `bench run-tests`, which does not
collect these pytest-style functions. They guard nothing unless run by hand. They also
exercise litellm's wire behaviour (via an api_base override), not Huf's request building,
except where a Huf helper is named in the test.

Run: ``python -m pytest huf/ai/tests/test_vendor_wire_contracts_mock.py``
Live tests (not written here) need: GROQ_API_KEY, MISTRAL_API_KEY (chat, Voxtral STT,
OCR, speech) and ELEVENLABS_API_KEY (Scribe STT, TTS) set in the environment or seeded
into an AI Provider / Elevenlabs Settings record on a bench.
"""

from __future__ import annotations

import asyncio
import base64
import functools
import json
import threading
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

FAKE_KEY = "test-key-not-a-real-credential"
AUDIO_BYTES = b"ID3\x04\x00fake-mp3-payload"
PDF_BYTES = b"%PDF-1.4 fake pdf payload"


# ---------------------------------------------------------------------------
# Fake vendor HTTP server
# ---------------------------------------------------------------------------


class FakeVendor:
	"""Records every request and answers from a route table keyed by (method, path)."""

	def __init__(self):
		self.requests: list[dict] = []
		self.routes: dict[tuple[str, str], object] = {}
		owner = self

		class Handler(BaseHTTPRequestHandler):
			def log_message(self, *args):  # keep pytest output clean
				return

			def _handle(self):
				length = int(self.headers.get("Content-Length") or 0)
				body = self.rfile.read(length) if length else b""
				record = {
					"method": self.command,
					"path": self.path.split("?", 1)[0],
					"headers": {k.lower(): v for k, v in self.headers.items()},
					"body": body,
				}
				owner.requests.append(record)
				route = owner.routes.get((self.command, record["path"]))
				if route is None:
					status, ctype, payload = 404, "application/json", b'{"detail":"no route"}'
				else:
					status, ctype, payload = route(record)
				self.send_response(status)
				self.send_header("Content-Type", ctype)
				self.send_header("Content-Length", str(len(payload)))
				self.end_headers()
				self.wfile.write(payload)

			do_GET = _handle
			do_POST = _handle

		self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
		self._server.daemon_threads = True
		self.base = f"http://127.0.0.1:{self._server.server_address[1]}"
		self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
		self._thread.start()

	def route(self, method: str, path: str, handler):
		self.routes[(method, path)] = handler

	def json_route(self, method: str, path: str, payload: dict, status: int = 200):
		raw = json.dumps(payload).encode()
		self.route(method, path, lambda _rec: (status, "application/json", raw))

	def last(self, path: str) -> dict:
		matches = [r for r in self.requests if r["path"] == path]
		assert matches, f"no request recorded for {path}; saw {[r['path'] for r in self.requests]}"
		return matches[-1]

	def close(self):
		self._server.shutdown()
		self._server.server_close()


@pytest.fixture
def vendor():
	server = FakeVendor()
	yield server
	server.close()


def _json(record: dict):
	assert record["headers"].get("content-type", "").startswith("application/json"), record["headers"]
	return json.loads(record["body"])


def _multipart(record: dict) -> dict:
	"""Parse a multipart/form-data body. File parts map to (filename, bytes); fields to str."""
	raw_ct = record["headers"]["content-type"]
	assert raw_ct.startswith("multipart/form-data"), raw_ct
	message = BytesParser(policy=policy.default).parsebytes(
		b"Content-Type: " + raw_ct.encode() + b"\r\n\r\n" + record["body"]
	)
	fields: dict = {}
	for part in message.iter_parts():
		name = part.get_param("name", header="content-disposition")
		payload = part.get_payload(decode=True)
		if part.get_filename() is not None:
			fields[name] = (part.get_filename(), payload)
		else:
			fields[name] = payload.decode()
	return fields


@pytest.fixture
def vendor_routed(vendor, monkeypatch):
	"""Point litellm calls at the fake vendor by model prefix, as an api_base override.

	Huf passes ``api_base`` from the provider record when one is configured
	(``_resolve_api_base``); this fixture stands in for that configuration
	without touching Huf code. Calls that already carry ``api_base`` are untouched.
	"""
	import litellm

	bases = {
		"groq/": f"{vendor.base}/openai/v1",
		"mistral/": f"{vendor.base}/v1",
		"elevenlabs/": vendor.base,
	}

	def _with_base(fn):
		@functools.wraps(fn)
		def wrapper(*args, **kwargs):
			model = str(kwargs.get("model", ""))
			if not kwargs.get("api_base"):
				for prefix, base in bases.items():
					if model.startswith(prefix):
						kwargs["api_base"] = base
						break
			return fn(*args, **kwargs)

		return wrapper

	for name in ("completion", "transcription", "speech", "ocr"):
		monkeypatch.setattr(litellm, name, _with_base(getattr(litellm, name)))
	return vendor


@pytest.fixture
def sample_mp3(tmp_path):
	path = tmp_path / "clip.mp3"
	path.write_bytes(AUDIO_BYTES)
	return str(path)


@pytest.fixture
def sample_pdf(tmp_path):
	path = tmp_path / "scan.pdf"
	path.write_bytes(PDF_BYTES)
	return str(path)


# ---------------------------------------------------------------------------
# Chat: Groq and Mistral
# ---------------------------------------------------------------------------


def _chat_response(model: str, text: str) -> dict:
	return {
		"id": "chatcmpl-test-0001",
		"object": "chat.completion",
		"created": 1730241104,
		"model": model,
		"choices": [
			{
				"index": 0,
				"message": {"role": "assistant", "content": text},
				"logprobs": None,
				"finish_reason": "stop",
			}
		],
		"usage": {"prompt_tokens": 18, "completion_tokens": 4, "total_tokens": 22},
	}


def test_huf_normalizes_groq_and_mistral_chat_models_to_litellm_prefix():
	"""Huf's model normalizer keeps the provider prefix litellm routes on."""
	from huf.ai.providers.litellm import _normalize_model_name

	assert _normalize_model_name("llama-3.3-70b-versatile", "groq", "groq") == "groq/llama-3.3-70b-versatile"
	assert _normalize_model_name("mistral-small-latest", "mistral", "mistral") == "mistral/mistral-small-latest"


def _groq_chat_response(text: str, *, with_service_tier: bool = True) -> dict:
	payload = _chat_response("llama-3.3-70b-versatile", text)
	payload["system_fingerprint"] = "fp_test"
	if with_service_tier:
		# litellm 1.103.2 reads ``service_tier`` without a default in the Groq
		# transformation. The Groq docs example omits it; see the xfail below.
		payload["service_tier"] = "on_demand"
	return payload


def test_groq_chat_completion_wire_contract(vendor_routed):
	import litellm

	vendor_routed.json_route(
		"POST",
		"/openai/v1/chat/completions",
		_groq_chat_response("Hallo!"),
	)
	response = litellm.completion(
		model="groq/llama-3.3-70b-versatile",
		messages=[{"role": "user", "content": "Say hello"}],
		api_key=FAKE_KEY,
		temperature=0.3,
	)

	req = vendor_routed.last("/openai/v1/chat/completions")
	assert req["method"] == "POST"
	assert req["headers"]["authorization"] == f"Bearer {FAKE_KEY}"
	body = _json(req)
	assert body["model"] == "llama-3.3-70b-versatile"  # provider prefix stripped on the wire
	assert body["messages"] == [{"role": "user", "content": "Say hello"}]
	assert body["temperature"] == 0.3
	assert response.choices[0].message.content == "Hallo!"


def test_mistral_chat_completion_wire_contract(vendor_routed):
	import litellm

	vendor_routed.json_route(
		"POST",
		"/v1/chat/completions",
		_chat_response("mistral-small-latest", "Bonjour!"),
	)
	response = litellm.completion(
		model="mistral/mistral-small-latest",
		messages=[{"role": "user", "content": "Say hello"}],
		api_key=FAKE_KEY,
	)

	req = vendor_routed.last("/v1/chat/completions")
	assert req["headers"]["authorization"] == f"Bearer {FAKE_KEY}"
	body = _json(req)
	assert body["model"] == "mistral-small-latest"
	assert response.choices[0].message.content == "Bonjour!"
	assert response.usage.total_tokens == 22


@pytest.mark.xfail(
	strict=False,  # litellm >= ~1.112 defaults service_tier to None and passes; older versions fail
	reason="older litellm Groq transform needs service_tier in the response; the Groq docs example omits it",
)
def test_groq_chat_response_without_service_tier_parses(vendor_routed):
	import litellm

	vendor_routed.json_route("POST", "/openai/v1/chat/completions", _groq_chat_response("Hi", with_service_tier=False))
	response = litellm.completion(
		model="groq/llama-3.3-70b-versatile",
		messages=[{"role": "user", "content": "Say hi"}],
		api_key=FAKE_KEY,
	)
	assert response.choices[0].message.content == "Hi"


def test_groq_chat_rate_limit_maps_to_litellm_exception(vendor_routed):
	"""A vendor 429 must surface as an exception Huf's retry/fallback code can catch."""
	import litellm

	vendor_routed.route(
		"POST",
		"/openai/v1/chat/completions",
		lambda _rec: (429, "application/json", b'{"error":{"message":"Rate limit reached","type":"tokens"}}'),
	)
	with pytest.raises(litellm.RateLimitError):
		litellm.completion(
			model="groq/llama-3.3-70b-versatile",
			messages=[{"role": "user", "content": "x"}],
			api_key=FAKE_KEY,
			num_retries=0,
		)


# ---------------------------------------------------------------------------
# STT: Huf's _call_stt_provider (audio_service) for Groq, Mistral Voxtral, ElevenLabs Scribe
# ---------------------------------------------------------------------------


def _stt(provider: str, model: str, path: str):
	from huf.ai.audio_service import _call_stt_provider

	return _call_stt_provider(
		provider_name=provider,
		normalized_model=model,
		api_key=FAKE_KEY,
		file_path=path,
		language="en",
	)


def test_huf_default_stt_models_for_groq_mistral_elevenlabs():
	from huf.ai.audio_service import DEFAULT_STT_MODELS

	assert DEFAULT_STT_MODELS["groq"] == "groq/whisper-large-v3-turbo"
	assert DEFAULT_STT_MODELS["mistral"] == "mistral/voxtral-mini-latest"
	assert DEFAULT_STT_MODELS["elevenlabs"] == "elevenlabs/scribe_v2"


def test_groq_stt_multipart_wire_contract(vendor_routed, sample_mp3):
	vendor_routed.json_route("POST", "/openai/v1/audio/transcriptions", {"text": "hello from groq", "x_groq": {"id": "req_1"}})

	result = _stt("groq", "groq/whisper-large-v3-turbo", sample_mp3)

	req = vendor_routed.last("/openai/v1/audio/transcriptions")
	assert req["headers"]["authorization"] == f"Bearer {FAKE_KEY}"
	fields = _multipart(req)
	assert fields["model"] == "whisper-large-v3-turbo"
	assert fields["language"] == "en"
	filename, payload = fields["file"]
	assert filename.endswith(".mp3")
	assert payload == AUDIO_BYTES
	assert result == "hello from groq"


def test_mistral_voxtral_stt_multipart_wire_contract(vendor_routed, sample_mp3):
	vendor_routed.json_route(
		"POST",
		"/v1/audio/transcriptions",
		{"language": "en", "model": "voxtral-mini-latest", "segments": [], "text": "hello from voxtral", "usage": {}},
	)

	result = _stt("mistral", "mistral/voxtral-mini-latest", sample_mp3)

	req = vendor_routed.last("/v1/audio/transcriptions")
	assert req["headers"]["authorization"] == f"Bearer {FAKE_KEY}"
	fields = _multipart(req)
	assert fields["model"] == "voxtral-mini-latest"
	assert fields["file"][1] == AUDIO_BYTES
	assert result == "hello from voxtral"


def test_elevenlabs_scribe_stt_wire_contract(vendor_routed, sample_mp3):
	vendor_routed.json_route(
		"POST",
		"/v1/speech-to-text",
		{
			"language_code": "en",
			"language_probability": 0.98,
			"text": "hello from scribe",
			"words": [{"end": 0.5, "logprob": -0.1, "speaker_id": "speaker_1", "start": 0, "text": "hello", "type": "word"}],
		},
	)

	result = _stt("elevenlabs", "elevenlabs/scribe_v2", sample_mp3)

	req = vendor_routed.last("/v1/speech-to-text")
	assert req["headers"]["xi-api-key"] == FAKE_KEY
	fields = _multipart(req)
	assert fields["model_id"] == "scribe_v2"
	assert fields["file"][1] == AUDIO_BYTES
	assert result == "hello from scribe"


def test_stt_vendor_auth_failure_returns_error_dict_not_exception(vendor_routed, sample_mp3):
	"""Huf must turn a vendor 401 into a failure dict (the caller shows it), not raise."""
	vendor_routed.route(
		"POST",
		"/v1/speech-to-text",
		lambda _rec: (401, "application/json", b'{"detail":{"status":"invalid_api_key"}}'),
	)

	result = _stt("elevenlabs", "elevenlabs/scribe_v2", sample_mp3)

	assert isinstance(result, dict)
	assert result["success"] is False
	assert result["error"].startswith("Transcription failed:")


# ---------------------------------------------------------------------------
# TTS: the litellm.speech call Huf builds in handlers/media.py
# ---------------------------------------------------------------------------


def test_huf_default_tts_voices_for_elevenlabs_and_mistral():
	from huf.ai.handlers.media import _get_default_voice

	assert _get_default_voice("elevenlabs") == "21m00Tcm4TlvDq8ikWAM"
	assert _get_default_voice("mistral") == "mistral-male-1"


def test_elevenlabs_tts_wire_contract(vendor_routed):
	"""Same speech_params Huf builds (media.py): model, input, voice, api_key, optional response_format."""
	import litellm

	voice = "21m00Tcm4TlvDq8ikWAM"
	vendor_routed.route(
		"POST",
		f"/v1/text-to-speech/{voice}",
		lambda _rec: (200, "audio/mpeg", AUDIO_BYTES),
	)
	response = litellm.speech(
		model="elevenlabs/eleven_multilingual_v2",
		input="Hello there",
		voice=voice,
		api_key=FAKE_KEY,
	)

	req = vendor_routed.last(f"/v1/text-to-speech/{voice}")
	assert req["headers"]["xi-api-key"] == FAKE_KEY
	body = _json(req)
	assert body["text"] == "Hello there"
	assert body["model_id"] == "eleven_multilingual_v2"
	assert response.content == AUDIO_BYTES


def test_mistral_speech_wire_contract_decodes_base64_audio(vendor_routed):
	import litellm

	vendor_routed.json_route(
		"POST",
		"/v1/audio/speech",
		{"audio_data": base64.b64encode(AUDIO_BYTES).decode()},
	)
	response = litellm.speech(
		model="mistral/voxtral-mini-tts-latest",
		input="Your order shipped.",
		voice="mistral-male-1",
		api_key=FAKE_KEY,
	)

	req = vendor_routed.last("/v1/audio/speech")
	assert req["headers"]["authorization"] == f"Bearer {FAKE_KEY}"
	body = _json(req)
	assert body["model"] == "voxtral-mini-tts-latest"
	assert body["input"] == "Your order shipped."
	assert body["voice_id"] == "mistral-male-1"
	assert response.content == AUDIO_BYTES


# ---------------------------------------------------------------------------
# OCR: Huf's _process_with_ocr_endpoint -> litellm.ocr -> Mistral /v1/ocr
# ---------------------------------------------------------------------------


def _ocr_response() -> dict:
	return {
		"pages": [
			{
				"index": 0,
				"markdown": "# Invoice 42\n\nTotal: 15.00",
				"images": [],
				"dimensions": {"dpi": 200, "height": 3210, "width": 1806},
			}
		],
		"model": "mistral-ocr-2505-completion",
		"document_annotation": None,
		"usage_info": {"pages_processed": 1, "doc_size_bytes": len(PDF_BYTES)},
	}


def test_mistral_ocr_wire_contract_via_huf_helper(vendor_routed, sample_pdf):
	from huf.ai.ocr_engine import _process_with_ocr_endpoint

	vendor_routed.json_route("POST", "/v1/ocr", _ocr_response())

	result = asyncio.run(
		_process_with_ocr_endpoint(sample_pdf, "mistral/mistral-ocr-latest", FAKE_KEY, "application/pdf")
	)

	req = vendor_routed.last("/v1/ocr")
	assert req["headers"]["authorization"] == f"Bearer {FAKE_KEY}"
	body = _json(req)
	assert body["model"] == "mistral-ocr-latest"
	assert body["document"]["type"] == "document_url"
	expected_uri = "data:application/pdf;base64," + base64.b64encode(PDF_BYTES).decode()
	assert body["document"]["document_url"] == expected_uri
	assert "pages" not in body  # no page filter when Huf gets pages=None
	assert result.success is True
	assert "Invoice 42" in result.text


def test_groq_service_tier_xfail_is_not_strict():
	"""The service_tier xfail must tolerate litellm versions where it passes (XPASS must not fail)."""
	import inspect
	import re

	src = inspect.getsource(test_groq_chat_response_without_service_tier_parses)
	marks = [m for m in test_groq_chat_response_without_service_tier_parses.pytestmark if m.name == "xfail"]
	assert marks and marks[0].kwargs.get("strict") is False
	assert src
	assert re.search(r"def test_", src)
