"""Chunk preview before indexing (RAG UX n06 / P2-1).

Splits a staged file, pasted text or web page with the source's chunk settings
(or the caller's) and returns the chunks without writing anything to the index.
"""

import frappe
from frappe import _

from huf.ai.knowledge.chunkers.sentence import chunk_text
from huf.ai.knowledge.ingestion.ocr import apply_ocr_fallback, has_text, ocr_available
from huf.ai.knowledge.api.safe_input import parse_int_arg

MAX_PREVIEW_CHUNKS = 40
MAX_TEXT_CHARS = 2_000_000
# The Knowledge Source doctype rejects a size under 100 and turns an overlap of 0 into 50,
# so the preview offers only what indexing will really use.
MIN_CHUNK_SIZE, MAX_CHUNK_SIZE = 100, 4096
MIN_OVERLAP = 10
CACHE_SECONDS = 600
# A web page can change at any moment and we hold no validators for it, so its preview lives only briefly.
URL_CACHE_SECONDS = 30
DEFAULT_SIZE, DEFAULT_OVERLAP = 512, 50


def _deny(message: str):
	frappe.throw(message, frappe.PermissionError)


def count_tokens(text: str) -> int:
	"""Token count the splitter uses; a 4-chars-per-token estimate if no tokenizer is installed."""
	try:
		from llama_index.core.utils import get_tokenizer

		return len(get_tokenizer()(text))
	except Exception:  # noqa: BLE001 - estimate is fine for a preview label
		return max(1, len(text) // 4)


def clamp_settings(chunk_size, chunk_overlap, default_size=DEFAULT_SIZE, default_overlap=DEFAULT_OVERLAP):
	chunk_size = parse_int_arg(chunk_size, "chunk_size")
	chunk_overlap = parse_int_arg(chunk_overlap, "chunk_overlap")
	size = int(chunk_size or default_size or DEFAULT_SIZE)
	size = min(max(size, MIN_CHUNK_SIZE), MAX_CHUNK_SIZE)
	overlap = int(default_overlap or DEFAULT_OVERLAP if chunk_overlap in (None, "") else chunk_overlap)
	overlap = min(max(overlap, MIN_OVERLAP), size // 2)
	return size, overlap


def split_preview(text: str, chunk_size: int, chunk_overlap: int) -> dict:
	"""Chunk ``text`` and describe the result. Pure apart from the tokenizer."""
	if not has_text(text):
		return {"no_text": True, "chunks": [], "total_chunks": 0, "total_tokens": 0, "character_count": 0}
	chunks = chunk_text(text=text, chunk_size=chunk_size, chunk_overlap=chunk_overlap)
	shown = [
		{
			"index": c.chunk_index,
			"text": c.text,
			"tokens": count_tokens(c.text),
			"char_start": c.char_start,
			"char_end": c.char_end,
		}
		for c in chunks[:MAX_PREVIEW_CHUNKS]
	]
	return {
		"no_text": False,
		"chunks": shown,
		"total_chunks": len(chunks),
		"total_tokens": sum(c["tokens"] for c in shown) if len(chunks) <= MAX_PREVIEW_CHUNKS else None,
		"character_count": len(text),
	}


def _check_file(file_name: str):
	"""Read access to the File record, and only uploads meant for knowledge (checked on every call, cached or not)."""
	if not frappe.has_permission("File", "read", doc=file_name):
		_deny(_("Not permitted to read this file"))
	file_doc = frappe.get_doc("File", file_name)
	if file_doc.attached_to_doctype not in (None, "", "Knowledge Source", "Knowledge Input"):
		_deny(_("This file cannot be previewed here"))
	return file_doc


def _extract_file(file_name: str, use_ocr: bool):
	file_doc = _check_file(file_name)
	from huf.ai.knowledge.extractors import TextExtractor

	file_type = file_doc.file_type or file_doc.file_name
	extracted = TextExtractor.get_extractor(file_type).extract(file_doc.get_full_path())
	if use_ocr and not has_text(extracted.text):
		extracted = apply_ocr_fallback(extracted, file_doc.name, file_type, file_doc.file_name)
	return extracted


def _cached_text(key: str, loader, ttl: int = CACHE_SECONDS) -> dict:
	cache = frappe.cache()
	hit = cache.get_value(key)
	if hit:
		return hit
	extracted = loader()
	value = {
		"text": (extracted.text or "")[:MAX_TEXT_CHARS],
		"ocr": bool((extracted.metadata or {}).get("ocr")),
	}
	cache.set_value(key, value, expires_in_sec=ttl)
	return value


@frappe.whitelist(methods=["POST"])
def preview_chunks(
	knowledge_source: str,
	file: str | None = None,
	text: str | None = None,
	url: str | None = None,
	chunk_size=None,
	chunk_overlap=None,
	use_ocr=0,
) -> dict:
	"""Preview how one input would be split. Writes nothing to the index.

	Pass exactly one of ``file`` (a File name from a private upload), ``text`` or
	``url``. ``use_ocr`` reads a scanned PDF with the OCR model, if one is set up.
	"""
	if not frappe.has_permission("Knowledge Source", "write", doc=knowledge_source):
		_deny(_("Not permitted to add content to Knowledge Source {0}").format(knowledge_source))
	if not frappe.has_permission("Knowledge Input", "create"):
		_deny(_("Not permitted to add Knowledge Inputs"))
	if sum(bool(v) for v in (file, text, url)) != 1:
		frappe.throw(_("Pass exactly one of file, text or url"))

	src = (
		frappe.db.get_value(
			"Knowledge Source", knowledge_source, ["chunk_size", "chunk_overlap"], as_dict=True
		)
		or {}
	)
	size, overlap = clamp_settings(chunk_size, chunk_overlap, src.get("chunk_size"), src.get("chunk_overlap"))
	want_ocr = bool(parse_int_arg(use_ocr, "use_ocr", 0))

	if file:
		_check_file(file)
		modified = frappe.db.get_value("File", file, "modified")
		key = f"knowledge_preview:{frappe.session.user}:{file}:{modified}:{int(want_ocr)}"
		loaded = _cached_text(key, lambda: _extract_file(file, want_ocr))
	elif url:
		from huf.ai.http_handler import validate_url

		ok, error = validate_url(url)
		if not ok:
			frappe.throw(_("Invalid URL: {0}").format(error))
		from huf.ai.knowledge.extractors import TextExtractor

		loaded = _cached_text(
			f"knowledge_preview:{frappe.session.user}:url:{url}",
			lambda: TextExtractor.get_extractor("url").extract(url),
			ttl=URL_CACHE_SECONDS,
		)
	else:
		loaded = {"text": text[:MAX_TEXT_CHARS], "ocr": False}

	result = split_preview(loaded["text"], size, overlap)
	result.update(
		{
			"chunk_size": size,
			"chunk_overlap": overlap,
			"source_chunk_size": src.get("chunk_size") or DEFAULT_SIZE,
			"source_chunk_overlap": src.get("chunk_overlap")
			if src.get("chunk_overlap") is not None
			else DEFAULT_OVERLAP,
			"used_ocr": loaded["ocr"],
			"ocr_available": ocr_available() if result["no_text"] else False,
			"truncated": result["total_chunks"] > MAX_PREVIEW_CHUNKS,
		}
	)
	return result
