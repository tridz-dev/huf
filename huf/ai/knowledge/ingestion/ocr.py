"""OCR fallback for scanned PDFs, reusing ``huf.ai.ocr_engine`` (RAG UX P2-1, F-065).

A scanned PDF has pages but no text layer, so the PDF extractor returns an empty
string. When an AI Model with the OCR modality (and an API key) exists, the
engine reads the pages instead. Without one the caller keeps the empty text and
the input is honestly marked Skipped / No Text.
"""

import asyncio

import frappe

OCR_MODALITY = "OCR"


def has_modality(modalities: str | None, modality: str) -> bool:
	"""True when ``modality`` is one of the comma-separated tokens (exact, case-insensitive)."""
	return modality.lower() in {t.strip().lower() for t in (modalities or "").split(",")}


def has_text(text: str | None) -> bool:
	return bool((text or "").strip())


def find_ocr_model() -> dict | None:
	"""First AI Model with the OCR modality whose provider has an API key, else None."""
	rows = frappe.get_all(
		"AI Model",
		filters={"modalities": ["like", f"%{OCR_MODALITY}%"]},
		fields=["name", "model_name", "provider", "modalities"],
		order_by="creation asc",
	)
	# LIKE is only a prefilter ('Docr' matches); keep exact comma-separated tokens.
	rows = [r for r in rows if has_modality(r.get("modalities"), OCR_MODALITY)]
	for row in rows:
		if not row.provider:
			continue
		try:
			key = frappe.get_doc("AI Provider", row.provider).get_password("api_key", raise_exception=False)
		except Exception:  # noqa: BLE001, S112
			continue
		if key:
			return {"name": row.name, "model_name": row.model_name, "provider": row.provider}
	return None


def ocr_available() -> bool:
	return find_ocr_model() is not None


def is_pdf_file(file_type: str | None, file_name: str | None) -> bool:
	return (file_type or "").lower() in ("application/pdf", "pdf", ".pdf") or (
		(file_name or "").lower().endswith(".pdf")
	)


def ocr_file_text(file_url: str) -> str:
	"""Run the OCR engine over a File (by ``file_url`` or File name). Returns "" when unavailable or failed."""
	model = find_ocr_model()
	if not model:
		return ""
	from huf.ai.ocr_engine import extract_document

	is_url = file_url.startswith("/")
	agent_stub = frappe._dict(provider=model["provider"], name=None)
	result = asyncio.run(
		extract_document(
			agent_doc=agent_stub,
			file_id=None if is_url else file_url,
			file_url=file_url if is_url else None,
			model=model["name"],
			create_message=False,
		)
	)
	if not result.success:
		frappe.log_error(title="Knowledge OCR fallback", message=str(result.error)[:500])
		return ""
	return result.text or ""


def apply_ocr_fallback(extracted, file_url: str, file_type: str | None, file_name: str | None):
	"""Fill an empty PDF extraction from OCR. Returns the (possibly updated) extraction."""
	if has_text(extracted.text) or not is_pdf_file(file_type, file_name):
		return extracted
	text = ocr_file_text(file_url)
	if has_text(text):
		extracted.text = text
		extracted.character_count = len(text)
		extracted.metadata = {**(extracted.metadata or {}), "ocr": True}
	return extracted
