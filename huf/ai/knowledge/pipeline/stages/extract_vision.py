"""``extract_vision``: describe image files (figures, tables, text) with a vision LLM.

Opt-in per source (file content is sent to the provider). Each image becomes a
single page so ``page_offsets`` / page metadata keep working.
"""

from __future__ import annotations

import os

from ..base import Stage
from .extract_ocr import IMAGE_EXTS, resolve_input_path, _run_ocr


class ExtractVisionStage(Stage):
	name = "extract_vision"
	phase = "extract"
	version = "1"
	config_schema = {
		"vision_model": {"type": "string", "default": ""},
		"max_cost": {"type": "number", "default": 0},
		"cost_per_file": {"type": "number", "default": 0},
	}

	def apply(self, doc, ctx, config):
		path = resolve_input_path(ctx)
		if os.path.splitext(path)[1].lower() not in IMAGE_EXTS:
			return  # only image files; other types use the default extractor
		if config["max_cost"] > 0 and config["cost_per_file"] > config["max_cost"]:
			raise ValueError("Vision cost cap is below the per-file cost")
		result = _run_ocr(path, "vision", config["vision_model"] or None, None)
		if not result.success:
			raise ValueError(f"Vision extraction failed: {result.error}")
		doc.text = result.text
		doc.title = os.path.basename(path)
		doc.character_count = len(result.text)
		doc.metadata = {
			**(doc.metadata or {}),
			"file_type": os.path.splitext(path)[1].lstrip("."),
			"pages": 1,
			"page_offsets": [[0, 1]],
			"extraction": {"strategy": "vision", "model": result.model, "ocr": True},
		}
