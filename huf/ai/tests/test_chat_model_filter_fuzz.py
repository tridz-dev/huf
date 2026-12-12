# Track-Item: det-edge-hunt
"""_is_chat_model / set_workspace_default_model edge cases (pure, frappe stubbed)."""

import unittest

from huf.ai.tests.test_agent_form_api import _ValErr, _fake_frappe, _load

M = _load(_fake_frappe())


class TestIsChatModel(unittest.TestCase):
	def chat(self, name=None, model_name=None, modalities=None):
		return M._is_chat_model({"name": name, "model_name": model_name, "modalities": modalities})

	def test_non_chat_names_excluded_case_insensitively(self):
		for n in ("text-embedding-3", "TEXT-EMBEDDING-3-LARGE", "whisper-1", "dall-e-3", "gpt-image-1", "tts-1", "Alternate-X"):
			self.assertFalse(self.chat(model_name=n, modalities="Text"), n)

	def test_chat_names_and_modalities(self):
		for mod in ("Text", "text", "Vision", "Text, Vision", " text ", "", None):
			self.assertTrue(self.chat(model_name="gpt-chat", modalities=mod), repr(mod))
		for mod in ("Embeddings", "Audio", "Image", "audio, image"):
			self.assertFalse(self.chat(model_name="gpt-chat", modalities=mod), repr(mod))

	def test_falls_back_to_name_then_empty(self):
		self.assertFalse(self.chat(name="my-embedding-model", model_name=None, modalities="Text"))
		self.assertTrue(self.chat(name=None, model_name=None, modalities="Text"))
		self.assertTrue(self.chat())

	def test_marker_substring_inside_a_real_chat_name_is_excluded(self):
		# documents current behaviour: plain substring match, so any name containing "tts"/"image" is filtered out
		self.assertFalse(self.chat(model_name="gpt-4o-image-preview", modalities="Text, Vision"))
		self.assertFalse(self.chat(model_name="matts-chat", modalities="Text"))


class TestSetWorkspaceDefault(unittest.TestCase):
	def test_blank_and_non_existent_model_rejected(self):
		for model in (None, "", "ghost"):
			f = _fake_frappe()
			f.db.get_value.return_value = None
			m = _load(f)
			with self.assertRaises(_ValErr, msg=repr(model)):
				m.set_workspace_default_model("OpenAI", model)
			f.db.set_single_value.assert_not_called()


if __name__ == "__main__":
	unittest.main()
