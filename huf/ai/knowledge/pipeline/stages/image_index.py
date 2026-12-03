"""``image_index``: tag chunks of image inputs so retrieval can return image references.

Runs after ``extract_vision`` / ``extract_ocr`` (the caption is the extracted text).
No-op unless ``Knowledge Source.index_images`` is set, so existing pipelines are
unchanged. Chunk metadata gets ``modality="image"``, ``image_caption`` and
``image_ref`` (``{"input", "file", "page", "bbox"}``). No file URL is stored: images
are only served through the permission-checked proxy in ``api/images.py``.
Multimodal embeddings are out of scope.
"""

from __future__ import annotations

import os

from ..base import Stage
from .extract_ocr import IMAGE_EXTS

MAX_CAPTION_CHARS = 500
MODALITY_IMAGE = "image"


def make_caption(text: str | None, limit: int = MAX_CAPTION_CHARS) -> str:
	"""Single-line, length-capped caption from extracted text."""
	return " ".join((text or "").split())[:limit]


def build_image_ref(input_name: str, file_name: str, page: int | None = None, bbox=None) -> dict:
	ref = {"input": input_name, "file": file_name, "page": page or 1}
	if bbox:
		ref["bbox"] = bbox
	return ref


def tag_image_chunks(chunks, caption: str, ref: dict) -> None:
	for chunk in chunks:
		chunk.metadata = {
			**(chunk.metadata or {}),
			"modality": MODALITY_IMAGE,
			"image_caption": caption,
			"image_ref": ref,
		}


class ImageIndexStage(Stage):
	name = "image_index"
	phase = "enrich"
	version = "1"
	config_schema = {}

	def apply(self, doc, ctx, config):
		if not getattr(ctx.source, "index_images", 0):
			return
		inp = ctx.input_doc
		if inp is None or getattr(inp, "input_type", None) != "File":
			return
		file_name = os.path.basename(getattr(inp, "file", None) or getattr(inp, "file_name", None) or "")
		if os.path.splitext(file_name)[1].lower() not in IMAGE_EXTS:
			return
		caption = make_caption(doc.text)
		if not caption:
			doc.trace.append({"stage": self.name, "note": "no caption/OCR text; image not tagged"})
			return
		tag_image_chunks(doc.chunks, caption, build_image_ref(inp.name, file_name))
