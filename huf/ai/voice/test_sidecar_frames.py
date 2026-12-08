"""Wire-format tests for the realtime sidecar: no network, no provider."""

import base64
import json
from unittest.mock import patch

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("aiohttp")

from huf.ai.voice.sidecar import app as sidecar


def test_session_update_is_ga_shaped_24k_pcm_with_input_transcription():
	event = sidecar.build_session_update()
	assert event["type"] == "session.update"
	session = event["session"]
	assert session["type"] == "realtime"
	assert session["audio"]["input"]["format"] == {"type": "audio/pcm", "rate": 24000}
	assert session["audio"]["output"]["format"] == {"type": "audio/pcm", "rate": 24000}
	assert session["audio"]["input"]["transcription"]["model"] == sidecar.INPUT_TRANSCRIPTION_MODEL
	assert session["audio"]["input"]["turn_detection"] == {"type": "server_vad"}
	# The retired beta shape must not come back.
	assert "input_audio_format" not in session and "modalities" not in session


def test_binary_mic_audio_is_wrapped_into_append_event():
	pcm = bytes(range(16))
	event = json.loads(sidecar.audio_append_event(pcm))
	assert event["type"] == "input_audio_buffer.append"
	assert base64.b64decode(event["audio"]) == pcm


@pytest.mark.parametrize(
	"event_type, transcript, role",
	[
		("response.output_audio_transcript.done", "Paris.", "agent"),
		("response.audio_transcript.done", "Paris.", "agent"),
		("conversation.item.input_audio_transcription.completed", "What is the capital of France?", "user"),
	],
)
def test_completed_transcripts_are_persisted_with_their_role(event_type, transcript, role):
	frame = json.dumps({"type": event_type, "transcript": transcript})
	with patch.object(sidecar, "record_voice_turn") as record, patch.object(sidecar, "frappe") as fake_frappe:
		sidecar._persist_completed_turn(frame, "cm", "conv", "agent-1")
	record.assert_called_once_with("cm", "conv", "agent-1", role=role, content=transcript)
	# The sidecar has no request lifecycle: the turn must be committed explicitly.
	fake_frappe.db.commit.assert_called_once_with()


def test_other_events_and_garbage_are_ignored():
	with patch.object(sidecar, "record_voice_turn") as record, patch.object(sidecar, "frappe") as fake_frappe:
		sidecar._persist_completed_turn('{"type":"response.output_audio.delta","delta":"AA=="}', "cm", "c", "a")
		sidecar._persist_completed_turn("not json", "cm", "c", "a")
	record.assert_not_called()
	fake_frappe.db.commit.assert_not_called()


def test_browser_pump_wraps_binary_and_relays_text():
	import asyncio

	sent = []

	class Provider:
		async def send_str(self, data):
			sent.append(data)

		async def send_bytes(self, data):  # pragma: no cover - must not be used any more
			raise AssertionError("raw binary must not reach the provider")

	class Browser:
		def __init__(self):
			self.messages = [
				{"type": "websocket.receive", "bytes": b"\x01\x02", "text": None},
				{"type": "websocket.receive", "text": '{"type":"response.create"}', "bytes": None},
				{"type": "websocket.disconnect"},
			]

		async def receive(self):
			return self.messages.pop(0)

	asyncio.run(sidecar._pump_browser_to_provider(Browser(), Provider()))
	assert json.loads(sent[0])["type"] == "input_audio_buffer.append"
	assert sent[1] == '{"type":"response.create"}'


def test_blank_transcript_is_not_persisted():
	frame = json.dumps({"type": "conversation.item.input_audio_transcription.completed", "transcript": "  "})
	with patch.object(sidecar, "record_voice_turn") as record, patch.object(sidecar, "frappe") as fake_frappe:
		sidecar._persist_completed_turn(frame, "cm", "c", "a")
	record.assert_not_called()
	fake_frappe.db.commit.assert_not_called()


def test_failed_write_is_rolled_back_not_committed():
	frame = json.dumps({"type": "response.output_audio_transcript.done", "transcript": "hi"})
	with patch.object(sidecar, "record_voice_turn", side_effect=RuntimeError("boom")), patch.object(
		sidecar, "frappe"
	) as fake_frappe:
		sidecar._persist_completed_turn(frame, "cm", "c", "a")
	fake_frappe.db.rollback.assert_called_once_with()
	fake_frappe.db.commit.assert_not_called()


def test_persistence_runs_off_the_event_loop_thread():
	import asyncio
	import threading

	frame = json.dumps({"type": "response.output_audio_transcript.done", "transcript": "hi"})
	threads = []

	def record(*a, **k):
		threads.append(threading.current_thread())

	class Provider:
		def __init__(self):
			self.frames = [type("F", (), {"type": sidecar.aiohttp.WSMsgType.TEXT, "data": frame})()]

		def __aiter__(self):
			return self

		async def __anext__(self):
			if not self.frames:
				raise StopAsyncIteration
			return self.frames.pop(0)

	class Browser:
		async def send_text(self, data):
			pass

	async def run():
		with patch.object(sidecar, "record_voice_turn", record), patch.object(sidecar, "frappe"):
			await sidecar._pump_provider_to_browser(Browser(), Provider(), agent_name="a", cm="cm", conversation="c")
		return threading.current_thread()

	loop_thread = asyncio.run(run())
	assert threads and threads[0] is not loop_thread


def test_safe_close_tolerates_browser_disconnect():
	import asyncio

	class WS:
		async def close(self, code, reason):
			raise sidecar.WebSocketDisconnect()

	asyncio.run(sidecar._safe_close(WS(), 1000, "bye"))


def test_proxy_sends_session_update_first_and_no_beta_header():
	import asyncio

	captured = {}

	class Provider:
		def __init__(self):
			self.sent = []

		async def send_str(self, data):
			self.sent.append(data)

		async def close(self):
			pass

		async def __aenter__(self):
			captured["provider"] = self
			return self

		async def __aexit__(self, *a):
			return False

	class Http:
		async def __aenter__(self):
			return self

		async def __aexit__(self, *a):
			return False

		def ws_connect(self, url, headers=None, heartbeat=None):
			captured["headers"] = headers
			return Provider()

	class Browser:
		async def close(self, code=1000, reason=""):
			pass

	async def stop_pumps(*a, **k):
		return None

	with patch.object(sidecar.aiohttp, "ClientSession", lambda: Http()), patch.object(
		sidecar, "_pump_browser_to_provider", stop_pumps
	), patch.object(sidecar, "_pump_provider_to_browser", stop_pumps):
		asyncio.run(sidecar._proxy_openai_realtime(Browser(), api_key="k", model_id="m"))
	assert "OpenAI-Beta" not in captured["headers"]
	assert json.loads(captured["provider"].sent[0])["type"] == "session.update"


def test_sidecar_module_has_launch_entry_point():
	import inspect

	source = inspect.getsource(sidecar)
	assert 'if __name__ == "__main__":' in source
	assert "uvicorn.run(app" in source
	assert "REALTIME_SIDECAR_PORT" in source
