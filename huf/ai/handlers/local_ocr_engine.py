"""Local (on-box) OCR engines for the opt-in ``fallback_local`` of the ``extract_ocr`` stage.

An engine reports a plain reason when it cannot run, so the caller can say why the
fallback did not help. The default engine wraps ``rapidocr-pdf`` (a declared but
optional dependency: it is only imported inside the engine, never at module load).
Swap engines with ``set_engine`` (tests inject fakes; another engine such as the
tesseract binary can be added behind the same three members).
"""

from __future__ import annotations

import importlib.util
import os
from typing import Protocol

MAX_LOCAL_OCR_BYTES = 25 * 1024 * 1024
MAX_LOCAL_OCR_PAGES = 50


class LocalOcrEngine(Protocol):
	name: str

	def unavailable_reason(self, path: str) -> str | None:
		"""Plain sentence why this engine cannot process ``path``, or None when it can."""

	def ocr_pages(self, path: str, indexes: list[int]) -> dict[int, str]:
		"""OCR the given 0-based page indexes; returns {index: text}. Raises on failure."""


class RapidOcrEngine:
	name = "rapidocr-pdf"

	def unavailable_reason(self, path: str) -> str | None:
		if os.path.splitext(path)[1].lower() != ".pdf":
			return "local OCR supports PDF files only"
		if importlib.util.find_spec("rapidocr_pdf") is None:
			return "local OCR engine (rapidocr-pdf) is not installed"
		try:
			if os.path.getsize(path) > MAX_LOCAL_OCR_BYTES:
				return f"file is larger than {MAX_LOCAL_OCR_BYTES // (1024 * 1024)} MB, too big for local OCR"
		except OSError:
			return "file could not be read"
		return None

	def ocr_pages(self, path: str, indexes: list[int]) -> dict[int, str]:
		from rapidocr_pdf import RapidOCRPDF

		# force_ocr: the caller already decided these pages need OCR; rows are [index, text, confidence].
		rows = RapidOCRPDF()(path, force_ocr=True, page_num_list=sorted(indexes))
		return {int(r[0]): (r[1] or "") for r in rows or [] if int(r[0]) in set(indexes)}


_engine: LocalOcrEngine = RapidOcrEngine()


def get_engine() -> LocalOcrEngine:
	return _engine


def set_engine(engine: LocalOcrEngine) -> None:
	global _engine
	_engine = engine


def run_local_ocr(path: str, indexes: list[int]) -> tuple[str, dict[int, str], int]:
	"""OCR ``indexes`` locally. Returns (engine_name, {index: non-empty text}, blank_page_count).

	Raises ``ValueError`` with a plain reason when the engine is unavailable, fails, or reads nothing.
	"""
	engine = get_engine()
	if len(indexes) > MAX_LOCAL_OCR_PAGES:
		raise ValueError(f"too many pages for local OCR (limit {MAX_LOCAL_OCR_PAGES})")
	reason = engine.unavailable_reason(path)
	if reason:
		raise ValueError(reason)
	try:
		pages = engine.ocr_pages(path, indexes)
	except Exception:  # noqa: BLE001
		raise ValueError("local OCR failed while reading the file") from None
	all_texts = {i: (pages.get(i) or "").strip() for i in indexes}
	# Pages the engine read as blank are dropped, so the caller keeps their existing text layer.
	texts = {i: t for i, t in all_texts.items() if t}
	if not texts:
		raise ValueError("local OCR found no text")
	return engine.name, texts, len(indexes) - len(texts)
