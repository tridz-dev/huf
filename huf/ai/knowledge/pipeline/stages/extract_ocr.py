"""``extract_ocr``: OCR scanned PDFs / images as an explicit extract-phase stage.

Strategy: ``auto`` OCRs only when the text layer is thinner than
``min_chars_per_page`` (a text PDF never calls OCR), ``always`` forces OCR,
``never`` keeps the text layer (a no-cost passthrough). OCR sends file content
to the configured provider, so the stage is opt-in per source. Heavy imports
(``ocr_engine``, ``frappe``) are lazy; the decision/merge helpers are pure.
"""

from __future__ import annotations

import os

from ..base import Stage

STRATEGIES = ("auto", "always", "never")
PDF_EXTS = (".pdf",)
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".tiff")


def page_budget(total_pages: int, max_pages: int, max_cost: float, cost_per_page: float) -> int:
	"""How many pages may be OCRed given the page and cost caps (0 = none)."""
	budget = total_pages
	if max_pages and max_pages > 0:
		budget = min(budget, max_pages)
	if max_cost and max_cost > 0 and cost_per_page and cost_per_page > 0:
		budget = min(budget, int(max_cost // cost_per_page))
	return max(budget, 0)


def pages_needing_ocr(strategy: str, page_texts: list[str], min_chars: int) -> list[int]:
	"""0-based indexes of pages to OCR for ``strategy``."""
	if strategy == "never":
		return []
	if strategy == "always":
		return list(range(len(page_texts)))
	return [i for i, t in enumerate(page_texts) if len((t or "").strip()) < min_chars]


def merge_pages(page_texts: list[str], ocr_by_index: dict[int, str]) -> tuple[str, list[list[int]]]:
	"""Join per-page text (OCR replaces the text layer) and compute ``page_offsets``."""
	parts = [ocr_by_index.get(i, t or "") for i, t in enumerate(page_texts)]
	offsets, pos = [], 0
	for i, part in enumerate(parts):
		offsets.append([pos, i + 1])
		pos += len(part) + 2
	return "\n\n".join(parts), offsets


def resolve_input_path(ctx) -> str:
	"""Local path of the Knowledge Input's file (File inputs only)."""
	import frappe

	doc = ctx.input_doc
	if doc is None or getattr(doc, "input_type", None) != "File":
		raise ValueError("OCR/vision stages only apply to File inputs")
	return frappe.get_doc("File", {"file_url": doc.file}).get_full_path()


def text_layer_pages(path: str) -> list[str]:
	"""Per-page text via pypdf; non-PDFs have a single empty page."""
	if os.path.splitext(path)[1].lower() not in PDF_EXTS:
		return [""]
	import pypdf

	with open(path, "rb") as f:
		return [(p.extract_text() or "") for p in pypdf.PdfReader(f).pages]


def _safe_reason(err) -> str:
	"""One plain sentence: raw exception text (paths, URLs, JSON, tracebacks) never reaches stored fields."""
	from huf.ai.knowledge.ingestion.stored_reason import is_raw

	text = str(err or "").strip().rstrip(".")
	if not text or (isinstance(err, BaseException) and not isinstance(err, ValueError)) or is_raw(text):
		return "the OCR provider returned an error"
	return text


def _run_ocr(path: str, mode: str, model: str | None, pages: str | None):
	from huf.ai import ocr_engine

	return ocr_engine.extract_for_pipeline(path, mode=mode, model=model, pages=pages)


class ExtractOcrStage(Stage):
	name = "extract_ocr"
	phase = "extract"
	version = "2"
	config_schema = {
		"strategy": {"type": "string", "default": "auto", "enum": list(STRATEGIES)},
		"min_chars_per_page": {"type": "integer", "default": 50},
		"ocr_model": {"type": "string", "default": ""},
		"max_pages": {"type": "integer", "default": 50},
		"max_cost": {"type": "number", "default": 0},
		"cost_per_page": {"type": "number", "default": 0},
		# Opt-in: when the OCR provider is missing or fails, read PDF pages with the on-box engine instead.
		"fallback_local": {"type": "boolean", "default": False},
	}

	def apply(self, doc, ctx, config):
		path = resolve_input_path(ctx)
		ext = os.path.splitext(path)[1].lower()
		if ext not in PDF_EXTS + IMAGE_EXTS:
			return  # not OCR-able: leave to the default extractor
		strategy = config["strategy"]
		if strategy == "never":
			return  # defer to the default extractor: identical to today
		page_texts = text_layer_pages(path) if ext in PDF_EXTS else [""]
		todo = pages_needing_ocr(strategy, page_texts, config["min_chars_per_page"])
		if not todo and ext in PDF_EXTS:
			text, offsets = merge_pages(page_texts, {})
			self._fill(doc, path, text, offsets, len(page_texts), strategy, None, False)
			return
		budget = page_budget(len(todo), config["max_pages"], config["max_cost"], config["cost_per_page"])
		if not budget:
			raise ValueError("OCR page/cost cap leaves no pages to process")
		if len(todo) > budget:
			doc.trace.append({"stage": self.name, "note": f"capped {len(todo)} -> {budget} pages"})
			todo = todo[:budget]
		pages_arg = ",".join(str(i) for i in todo) if ext in PDF_EXTS else None
		result, fallback_reason = self._provider_ocr(path, config, pages_arg)
		if result is None:
			if not config.get("fallback_local"):
				raise ValueError(f"OCR failed: {fallback_reason}")
			self._local_fallback(doc, path, ext, todo, page_texts, strategy, fallback_reason)
			return
		by_index = {int(p["index"]): p.get("text") or "" for p in (result.pages or [])}
		if ext in IMAGE_EXTS:
			by_index = {0: by_index.get(0) or result.text}
		text, offsets = merge_pages(page_texts, by_index)
		self._fill(doc, path, text, offsets, len(page_texts), strategy, result.model, True)

	def _provider_ocr(self, path, config, pages_arg):
		"""(result, None) on success, else (None, plain reason). Provider exceptions never escape."""
		try:
			result = _run_ocr(path, "ocr", config["ocr_model"] or None, pages_arg)
		except Exception as exc:  # noqa: BLE001
			return None, _safe_reason(exc)
		if not result.success:
			return None, _safe_reason(result.error)
		return result, None

	def _local_fallback(self, doc, path, ext, todo, page_texts, strategy, provider_reason):
		"""Opt-in on-box OCR after the provider failed. Always recorded in metadata and trace."""
		from huf.ai.handlers.local_ocr_engine import run_local_ocr

		try:
			engine, texts, empty = run_local_ocr(path, todo)
		except ValueError as exc:
			raise ValueError(
				f"OCR failed: {provider_reason}. Local fallback unavailable: {_safe_reason(exc)}"
			) from None
		text, offsets = merge_pages(page_texts, texts)
		self._fill(doc, path, text, offsets, len(page_texts), strategy, engine, True)
		doc.metadata["extraction"].update(
			{"fallback": "local", "fallback_reason": provider_reason, "empty_pages": empty}
		)
		note = f"OCR provider failed ({provider_reason}); used local OCR ({engine})"
		if empty:
			note += f"; {empty} of {len(todo)} pages had no text"
		doc.trace.append({"stage": self.name, "note": note})

	def _fill(self, doc, path, text, offsets, n_pages, strategy, model, used_ocr):
		doc.text = text
		doc.title = os.path.basename(path)
		doc.character_count = len(text)
		doc.metadata = {
			**(doc.metadata or {}),
			"file_type": os.path.splitext(path)[1].lstrip("."),
			"pages": n_pages,
			"page_offsets": offsets,
			"extraction": {"strategy": strategy, "model": model, "ocr": used_ocr},
		}
