"""T0 contract: seeded model catalogue vs the AI Model modality vocabulary.

Pure data assertions; no frappe site, DB, network or LLM.
"""

import json
import os
import re
import unittest

from huf.ai import model_catalogue as catalogue

PKG = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
AI_MODEL_JSON = os.path.join(PKG, "huf", "doctype", "ai_model", "ai_model.json")
AI_MODEL_PY = os.path.join(PKG, "huf", "doctype", "ai_model", "ai_model.py")


def _json_options():
    with open(AI_MODEL_JSON) as fh:
        fields = json.load(fh)["fields"]
    field = next(f for f in fields if f["fieldname"] == "modalities")
    return field, {o.strip() for o in (field.get("options") or "").split("\n") if o.strip()}


def _py_options():
    src = open(AI_MODEL_PY).read()
    block = re.search(r"MODEL_MODALITY_OPTIONS = \{(.*?)\}", src, re.S).group(1)
    return set(re.findall(r'"([^"]+)"', block))


def _mods(row):
    return [m for m in (row.get("modalities") or "").split(",")]


class TestModalityVocabulary(unittest.TestCase):
    # KNOWN DRIFT (product bug, reported not fixed): the doctype JSON offers
    # "Video" but AIModel._validate_modalities rejects it. When the validator
    # set gains "Video", this must become empty and the test then asserts parity.
    KNOWN_JSON_ONLY = {"Video"}

    def test_python_validator_set_matches_doctype_json(self):
        _field, opts = _json_options()
        self.assertEqual(opts - _py_options(), self.KNOWN_JSON_ONLY)
        self.assertEqual(_py_options() - opts, set())

    def test_required_modality_flags_exist(self):
        required = {"Text", "Vision", "OCR", "Transcription", "Text-to-Speech",
                    "Speech-to-Speech", "Embeddings", "Image", "Decision"}
        self.assertEqual(required, _py_options())


class TestSeededModalities(unittest.TestCase):
    def test_modalities_normalized_no_spaces_no_dupes_no_blanks(self):
        for row in catalogue.MODELS:
            raw = row.get("modalities")
            if raw is None:
                continue
            parts = _mods(row)
            self.assertNotIn("", parts, row["model_name"])
            self.assertEqual(raw, raw.strip(), row["model_name"])
            self.assertEqual(len(parts), len(set(parts)), row["model_name"])
            for p in parts:
                self.assertEqual(p, p.strip(), row["model_name"])

    def test_decision_never_seeded_by_catalogue(self):
        # Decision-only models are operator-created; a seeded one would be
        # filtered from every chat picker.
        for row in catalogue.MODELS:
            self.assertNotIn("Decision", _mods(row), row["model_name"])

    def test_vision_models_also_chat_capable(self):
        for row in catalogue.MODELS:
            mods = _mods(row)
            if "Vision" in mods:
                self.assertIn("Text", mods, row["model_name"])

    def test_embedding_models_are_embeddings_only(self):
        for row in catalogue.MODELS:
            mods = _mods(row)
            if "Embeddings" in mods:
                self.assertEqual(mods, ["Embeddings"], row["model_name"])

    def test_names_with_embed_marker_declare_embeddings(self):
        for row in catalogue.MODELS:
            name = row["model_name"].lower()
            if "embed" in name and "image" not in name:
                self.assertIn("Embeddings", _mods(row), row["model_name"])

    def test_speech_markers_declare_speech_modality(self):
        for row in catalogue.MODELS:
            name = row["model_name"].lower()
            mods = _mods(row)
            if "whisper" in name:
                self.assertIn("Transcription", mods, row["model_name"])
            if re.search(r"(^|[-/])tts($|-)", name):
                self.assertIn("Text-to-Speech", mods, row["model_name"])

    def test_every_provider_is_a_nonempty_string(self):
        for row in catalogue.MODELS:
            self.assertTrue(isinstance(row["provider"], str) and row["provider"].strip())

    def test_default_chat_candidates_exist_per_major_provider(self):
        for provider in ("OpenAI", "Anthropic", "Google"):
            chat = [r for r in catalogue.MODELS if r["provider"] == provider and "Text" in _mods(r)]
            self.assertTrue(chat, provider)


if __name__ == "__main__":
    unittest.main()
