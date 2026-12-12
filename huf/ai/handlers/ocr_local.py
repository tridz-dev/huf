"""Local OCR, file-level OCR cache and sync entry point for the OCR engine.

Kept out of huf/ai/ocr_engine.py so that module stays within its size budget.
ExtractionResult is imported lazily to avoid a circular import.
"""

import asyncio
import base64
import io

import frappe

from huf.ai.runtime.queues import KIND_OCR, enqueue_job

_VISION_MAX_PDF_PAGES = 15


def read_file_cache(file_doc, content_hash: str):
    from huf.ai.ocr_engine import ExtractionResult

    if file_doc.get("huf_ocr_file_hash") == content_hash and file_doc.get("huf_ocr_text"):
        return ExtractionResult(
            success=True,
            text=file_doc.huf_ocr_text,
            strategy=file_doc.get("huf_ocr_strategy", "cached"),
            model=file_doc.get("huf_ocr_model", ""),
            file_id=file_doc.name,
            file_name=file_doc.file_name,
            file_hash=content_hash,
            metadata={"cached": True},
        )
    return None


def write_file_cache(file_doc, result):
    if not result.success or not result.text:
        return
    try:
        file_doc.db_set("huf_ocr_text", result.text, update_modified=False)
        file_doc.db_set("huf_ocr_file_hash", result.file_hash, update_modified=False)
        file_doc.db_set("huf_ocr_strategy", result.strategy, update_modified=False)
        file_doc.db_set("huf_ocr_model", result.model, update_modified=False)
        file_doc.db_set("huf_ocr_at", frappe.utils.now(), update_modified=False)
    except Exception as e:
        frappe.log_error(f"Error writing to OCR cache on File {file_doc.name}: {e}", "OCR Engine")


def forced_local_strategy(mime_type: str, ext: str) -> str:
    from huf.ai.ocr_engine import _has_local_extractor, _is_pdf

    if _is_pdf(mime_type, ext):
        return "local_ocr"
    if _has_local_extractor(mime_type, ext) or mime_type.startswith("text/"):
        return "local"
    return "local_ocr"


def local_ocr_result(file_path: str, file_name: str):
    """RapidOCR extraction; success=False when it returns nothing."""
    from huf.ai.handlers.local_ocr import extract_pdf_with_rapidocr
    from huf.ai.ocr_engine import ExtractionResult

    text = extract_pdf_with_rapidocr(file_path)
    if text:
        return ExtractionResult(
            success=True,
            text=text,
            pages=[{"index": 0, "text": text}],
            strategy="local_ocr",
            model="rapidocr-pdf",
            file_name=file_name,
        )
    return ExtractionResult(
        success=False,
        error="Local OCR returned empty text or failed.",
        strategy="local_ocr",
        model="rapidocr-pdf",
        file_name=file_name,
    )


def pdf_fallback(file_path: str, file_name: str, extract_local):
    """Fallback for a failed PDF: RapidOCR when installed, else plain local text."""
    try:
        import rapidocr_pdf  # noqa: F401
    except ImportError:
        return extract_local(file_path, "application/pdf")
    result = local_ocr_result(file_path, file_name)
    return result if result.success else extract_local(file_path, "application/pdf")


def pdf_pages_as_image_parts(file_path: str) -> list:
    """Render up to 15 PDF pages as JPEG image_url parts (plus an omission note)."""
    import pypdfium2 as pdfium

    parts = []
    pdf = pdfium.PdfDocument(file_path)
    try:
        total_pages = len(pdf)
        for i in range(min(total_pages, _VISION_MAX_PDF_PAGES)):
            bitmap = pdf[i].render(scale=2)  # ~144 DPI
            buffer = io.BytesIO()
            bitmap.to_pil().save(buffer, format="JPEG", quality=85)
            b64 = base64.b64encode(buffer.getvalue()).decode("utf-8")
            parts.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})
        if total_pages > _VISION_MAX_PDF_PAGES:
            parts.append({
                "type": "text",
                "text": (
                    f"\n\n[Note: This PDF has {total_pages} pages. "
                    f"Only the first {_VISION_MAX_PDF_PAGES} pages were processed. "
                    f"Pages {_VISION_MAX_PDF_PAGES + 1}–{total_pages} were omitted.]"
                ),
            })
    finally:
        pdf.close()
    return parts


def extract_document_sync(agent_doc=None, **kwargs):
    """Synchronous wrapper around extract_document() for hooks, jobs and REST code."""
    from huf.ai.ocr_engine import extract_document

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop is not None:
        # Already inside a running loop: nested run needs nest_asyncio.
        import nest_asyncio

        nest_asyncio.apply(loop)
        return loop.run_until_complete(extract_document(agent_doc=agent_doc, **kwargs))

    new_loop = asyncio.new_event_loop()
    asyncio.set_event_loop(new_loop)
    try:
        return new_loop.run_until_complete(extract_document(agent_doc=agent_doc, **kwargs))
    finally:
        new_loop.close()


def process_file_upload(doc, method):
    """Enqueue local text extraction for an uploaded File so `huf_ocr_text` fills in
    asynchronously. Files with no extractor (archives, audio/video, ...) are skipped."""
    from huf.ai.ocr_engine import _has_local_extractor, _is_image, _is_pdf, _mime_type_and_extension

    mime_type, ext = _mime_type_and_extension(doc.get_full_path(), doc.file_type)
    if not (_is_pdf(mime_type, ext) or _is_image(mime_type, ext) or _has_local_extractor(mime_type, ext)):
        return
    try:
        enqueue_job(
            KIND_OCR, extract_document_sync, file_id=doc.name, force_refresh=False, timeout=300
        )
    except frappe.ValidationError:
        # huf_queue_strict with no OCR worker: never fail the File upload over background extraction.
        frappe.log_error(frappe.get_traceback(), "Huf OCR enqueue failed")
