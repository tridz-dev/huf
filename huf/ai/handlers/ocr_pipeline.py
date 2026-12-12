# Copyright (c) 2025, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Synchronous OCR/vision helpers for the knowledge pipeline (split out of ocr_engine)."""

import asyncio
import os
import re
from typing import TYPE_CHECKING

import frappe

if TYPE_CHECKING:
    from huf.ai.ocr_engine import ExtractionResult


# Providers whose LiteLLM integration has a dedicated OCR endpoint.
OCR_ENDPOINT_PROVIDERS = ("mistral", "azure")

_PREAMBLE_RE = re.compile(
    r"^\s*(?:sure|certainly|of course|okay|ok|here(?:'s| is| are)|below (?:is|are)|the (?:following|extracted)|"
    r"this (?:is|image|document|file)|i (?:can|have|will|'ve))\b[^\n]*(?::|\.)\s*$",
    re.IGNORECASE,
)
_CLOSING_RE = re.compile(
    r"^\s*(?:let me know|i hope this|if you (?:need|would like)|feel free)\b[^\n]*$", re.IGNORECASE
)


def clean_vision_text(text: str | None) -> str:
    """Strip model preamble/closing chatter, code fences and markdown emphasis from vision output.

    Table pipes and list bullets are kept (they carry layout), but ``**bold**``,
    ``__bold__``, ``*italic*``, heading hashes, horizontal rules and fences go.
    """
    lines = (text or "").replace("\r\n", "\n").split("\n")
    while lines and (not lines[0].strip() or _PREAMBLE_RE.match(lines[0]) or lines[0].strip().startswith("```")):
        lines.pop(0)
    while lines and (not lines[-1].strip() or _CLOSING_RE.match(lines[-1]) or lines[-1].strip() == "```"):
        lines.pop()
    out = []
    for line in lines:
        if line.strip().startswith("```") or re.fullmatch(r"\s*(?:-{3,}|\*{3,}|_{3,})\s*", line):
            continue
        line = re.sub(r"^\s{0,3}#{1,6}\s+", "", line)
        line = re.sub(r"(\*\*|__)(.+?)\1", r"\2", line)
        line = re.sub(r"(?<![\w*])\*(?!\s)([^*\n]+?)(?<!\s)\*(?![\w*])", r"\1", line)
        out.append(line.rstrip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def _has_key(model_name: str) -> bool:
    try:
        provider = frappe.db.get_value("AI Model", model_name, "provider")
        if not provider:
            return False
        return bool(frappe.get_doc("AI Provider", provider).get_password("api_key", raise_exception=False))
    except Exception:  # noqa: BLE001
        return False


def find_ocr_model(modality: str = "OCR") -> str | None:
    """Name of the first AI Model whose modalities include ``modality`` (None if none)."""
    rows = frappe.get_all(
        "AI Model",
        filters={"modalities": ["like", f"%{modality}%"]},
        fields=["name", "modalities"],
        order_by="creation asc",
    )
    # LIKE is only a prefilter ('Docr' matches); keep exact comma-separated tokens.
    wanted = modality.lower()
    rows = [
        r["name"]
        for r in rows
        if wanted in {t.strip().lower() for t in (r.get("modalities") or "").split(",")}
    ]
    return next((r for r in rows if _has_key(r)), rows[0] if rows else None)


def default_pipeline_model(mode: str) -> str | None:
    """Default model for a pipeline extract stage.

    OCR mode prefers an OCR-modality model and otherwise falls back to a
    Vision-modality one (the vision fallback in ``extract_for_pipeline``).
    """
    if mode == "ocr":
        return find_ocr_model("OCR") or find_ocr_model("Vision")
    return find_ocr_model("Vision")


def _parse_pages(pages: str | None, path: str) -> list[int]:
    """0-based page indexes from ``"0,2"``; all pages (max 50) of a PDF when empty."""
    if pages:
        return [int(p) for p in str(pages).split(",") if p.strip().isdigit()]
    try:
        import pypdfium2 as pdfium

        return list(range(min(len(pdfium.PdfDocument(path)), 50)))
    except Exception:  # noqa: BLE001
        return [0]


async def _vision_pages(path, normalized, api_key, mime_type, pages):
    """Vision-transcribe a PDF page by page so per-page text keeps its index."""
    from huf.ai.ocr_engine import ExtractionResult, _process_with_vision_model

    name = os.path.basename(path)
    if not _is_pdf_mime(mime_type):
        r = await _process_with_vision_model(path, normalized, api_key, mime_type, name, transcribe=True)
        return r
    texts, indexes = [], _parse_pages(pages, path)
    for i in indexes:
        r = await _process_with_vision_model(path, normalized, api_key, mime_type, name, page_index=i, transcribe=True)
        if not r.success:
            return r
        texts.append({"index": i, "text": r.text or ""})
    return ExtractionResult(
        success=True,
        text="\n\n".join(t["text"] for t in texts),
        pages=texts,
        strategy="vision",
        model=normalized,
        file_name=name,
    )


def _is_pdf_mime(mime_type: str) -> bool:
    return (mime_type or "").lower() == "application/pdf"


def has_ocr_endpoint(provider_name: str, normalized_model: str) -> bool:
    """Whether LiteLLM has an OCR endpoint for this provider/model (else use vision)."""
    prov = (provider_name or "").lower()
    head = (normalized_model or "").lower().split("/", 1)[0]
    return prov in OCR_ENDPOINT_PROVIDERS or head in ("mistral", "azure_ai") or re.search(r"(?<![a-z0-9])ocr(?![a-z0-9])", (normalized_model or "").lower()) is not None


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
        model_ref = model or default_pipeline_model(mode)
        if not model_ref:
            return ExtractionResult(
                success=False,
                error=(
                    f"No AI Model configured for {mode}: add an AI Model with the "
                    f"{'OCR or Vision' if mode == 'ocr' else 'Vision'} modality and an API key, "
                    "or set the stage's model explicitly"
                ),
                strategy=mode,
            )
        from huf.ai.handlers.media import _resolve_model_provider
        from huf.ai.ocr_engine import (
            _file_hash,
            _is_pdf_by_content,
            _mime_type_and_extension,
            _process_with_ocr_endpoint,
            _process_with_vision_model,
        )
        from huf.ai.providers.litellm import _normalize_model_name

        provider_link, provider_doc, api_key, model_name = _resolve_model_provider(model_ref, "", mode.upper())
        normalized = _normalize_model_name(model_name, provider_link)
        mime_type, _ext = _mime_type_and_extension(real, None)
        if _is_pdf_by_content(real):
            mime_type = "application/pdf"
        if mode == "ocr" and has_ocr_endpoint(getattr(provider_doc, "provider_name", provider_link), normalized):
            coro = _process_with_ocr_endpoint(real, normalized, api_key, mime_type, pages)
        elif mode == "ocr":
            # Gemini/OpenAI/Anthropic have no OCR endpoint: transcribe with the vision model instead.
            coro = _vision_pages(real, normalized, api_key, mime_type, pages)
        else:
            coro = _process_with_vision_model(real, normalized, api_key, mime_type, os.path.basename(real))
        result = asyncio.run(coro)
        if result.success and result.strategy == "vision":
            result.text = clean_vision_text(result.text)
            for p in result.pages or []:
                p["text"] = clean_vision_text(p.get("text"))
        result.file_hash = _file_hash(real)
        return result
    except Exception as exc:  # noqa: BLE001
        return ExtractionResult(success=False, error=str(exc)[:300], strategy=mode)
