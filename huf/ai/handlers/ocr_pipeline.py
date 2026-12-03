# Copyright (c) 2025, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Synchronous OCR/vision helpers for the knowledge pipeline (split out of ocr_engine)."""

import asyncio
import os
from typing import TYPE_CHECKING

import frappe

if TYPE_CHECKING:
    from huf.ai.ocr_engine import ExtractionResult


def find_ocr_model(modality: str = "OCR") -> str | None:
    """Name of the first AI Model whose modalities include ``modality`` (None if none)."""
    rows = frappe.get_all(
        "AI Model",
        filters={"modalities": ["like", f"%{modality}%"]},
        pluck="name",
        order_by="creation asc",
        limit=1,
    )
    return rows[0] if rows else None


def validate_pipeline_file(file_path: str) -> str:
    """Return a real path for ``file_path`` or raise ValueError.

    The file must exist, live under the site's public or private files area
    and not exceed ``_MAX_BASE64_FILE_SIZE``.
    """
    from frappe.utils import get_files_path

    from huf.ai.ocr_engine import _MAX_BASE64_FILE_SIZE

    real = os.path.realpath(file_path or "")
    if not real or not os.path.isfile(real):
        raise ValueError("File not found for OCR")
    roots = [os.path.realpath(get_files_path(is_private=p)) for p in (0, 1)]
    if not any(real.startswith(r + os.sep) for r in roots):
        raise ValueError("Resolved file path is outside the allowed files directory")
    if os.path.getsize(real) > _MAX_BASE64_FILE_SIZE:
        raise ValueError("File too large for OCR/vision extraction")
    return real


def extract_for_pipeline(
    file_path: str, mode: str = "ocr", model: str | None = None, pages: str | None = None
) -> "ExtractionResult":
    """Synchronous OCR (``mode='ocr'``) or vision (``mode='vision'``) of one file.

    Uses the explicit ``model`` or the first AI Model with the OCR (or Vision)
    modality. Never raises for provider errors; returns ``success=False``.
    """
    from huf.ai.ocr_engine import ExtractionResult

    try:
        real = validate_pipeline_file(file_path)
        model_ref = model or find_ocr_model("OCR" if mode == "ocr" else "Vision")
        if not model_ref:
            return ExtractionResult(success=False, error=f"No AI Model with {mode} modality configured")
        from huf.ai.handlers.media import _resolve_model_provider
        from huf.ai.ocr_engine import (
            _file_hash,
            _is_pdf_by_content,
            _mime_type_and_extension,
            _process_with_ocr_endpoint,
            _process_with_vision_model,
        )
        from huf.ai.providers.litellm import _normalize_model_name

        provider_link, _provider_doc, api_key, model_name = _resolve_model_provider(model_ref, "", mode.upper())
        normalized = _normalize_model_name(model_name, provider_link)
        mime_type, _ext = _mime_type_and_extension(real, None)
        if _is_pdf_by_content(real):
            mime_type = "application/pdf"
        coro = (
            _process_with_ocr_endpoint(real, normalized, api_key, mime_type, pages)
            if mode == "ocr"
            else _process_with_vision_model(real, normalized, api_key, mime_type, os.path.basename(real))
        )
        result = asyncio.run(coro)
        result.file_hash = _file_hash(real)
        return result
    except Exception as exc:  # noqa: BLE001
        return ExtractionResult(success=False, error=str(exc)[:300], strategy=mode)
