# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""STT/TTS honour a provider's API Base URL and Extra Headers (OpenAI-compatible gateways).

Run with: bench --site <site> run-tests --app huf --module huf.ai.tests.test_custom_gateway_audio
"""

import os
import tempfile
from unittest import TestCase
from unittest.mock import MagicMock, patch

from huf.ai import audio_service


def _provider(**kw):
	return {"api_base_url": kw.get("api_base_url", ""), "extra_headers": kw.get("extra_headers", ""), "is_local_llm": 0}


class TestSttGatewayParams(TestCase):
	def _call(self, provider_doc):
		seen = {}

		def fake(**kw):
			seen.update(kw)
			return MagicMock(text="hello")

		with tempfile.TemporaryDirectory() as d:
			path = os.path.join(d, "a.mp3")
			with open(path, "wb") as f:
				f.write(b"ID3")
			with patch("litellm.transcription", side_effect=fake):
				out = audio_service._call_stt_provider(
					provider_name="OrAudio",
					normalized_model="openai/some-stt",
					api_key="k",
					file_path=path,
					provider_doc=provider_doc,
				)
		self.assertEqual(out, "hello")
		return seen

	def test_api_base_and_headers_forwarded(self):
		seen = self._call(_provider(api_base_url="https://gw.example.com/v1", extra_headers='{"x-session": "huf"}'))
		self.assertEqual(seen["api_base"], "https://gw.example.com/v1")
		self.assertEqual(seen["extra_headers"], {"x-session": "huf"})

	def test_plain_provider_unchanged(self):
		seen = self._call(_provider())
		self.assertNotIn("api_base", seen)
		self.assertNotIn("extra_headers", seen)

	def test_no_provider_doc_unchanged(self):
		seen = self._call(None)
		self.assertNotIn("api_base", seen)
