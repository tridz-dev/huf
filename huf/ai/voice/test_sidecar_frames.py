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
		sidecar._try_persist_agent_turn(frame, "cm", "conv", "agent-1")
	record.assert_called_once_with("cm", "conv", "agent-1", role=role, content=transcript)
	# The sidecar has no request lifecycle: the turn must be committed explicitly.
	fake_frappe.db.commit.assert_called_once_with()


def test_other_events_and_garbage_are_ignored():
	with patch.object(sidecar, "record_voice_turn") as record, patch.object(sidecar, "frappe") as fake_frappe:
		sidecar._try_persist_agent_turn('{"type":"response.output_audio.delta","delta":"AA=="}', "cm", "c", "a")
		sidecar._try_persist_agent_turn("not json", "cm", "c", "a")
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
