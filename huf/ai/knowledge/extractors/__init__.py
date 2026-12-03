"""Text extraction from various file formats."""

from abc import ABC, abstractmethod
from typing import Optional
from dataclasses import dataclass


@dataclass
class ExtractedText:
	"""Result of text extraction."""
	text: str
	title: Optional[str] = None
	metadata: Optional[dict] = None
	character_count: int = 0
	
	def __post_init__(self):
		if self.character_count == 0:
			self.character_count = len(self.text)


class ImageExtractor:
	"""Images need an OCR/vision extract stage; plain extraction cannot read them."""

	def extract(self, file_path: str) -> "ExtractedText":
		raise ValueError(
			"Image files require an enabled 'extract_ocr' or 'extract_vision' pipeline stage on the source"
		)


_IMAGE_TYPES = ("png", "jpg", "jpeg", "webp", "tiff", "image/png", "image/jpeg", "image/webp", "image/tiff")


class TextExtractor(ABC):
	"""Abstract base class for text extractors."""
	
	@abstractmethod
	def extract(self, file_path: str) -> ExtractedText:
		"""Extract text from file."""
		pass
	
	@staticmethod
	def get_extractor(file_type: str) -> "TextExtractor":
		"""Get appropriate extractor for file type."""
		if not file_type:
			file_type = "text/plain"
			
		file_type = file_type.lower().strip()
		
		extractors = {
			# PDF
			"application/pdf": "huf.ai.knowledge.extractors.pdf.PDFExtractor",
			"pdf": "huf.ai.knowledge.extractors.pdf.PDFExtractor",
			".pdf": "huf.ai.knowledge.extractors.pdf.PDFExtractor",
			
			# Word
			"application/vnd.openxmlformats-officedocument.wordprocessingml.document": 
				"huf.ai.knowledge.extractors.docx.DocxExtractor",
			"docx": "huf.ai.knowledge.extractors.docx.DocxExtractor",
			".docx": "huf.ai.knowledge.extractors.docx.DocxExtractor",
			
			# Excel
			"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet":
				"huf.ai.knowledge.extractors.xlsx.XlsxExtractor",
			"xlsx": "huf.ai.knowledge.extractors.xlsx.XlsxExtractor",
			".xlsx": "huf.ai.knowledge.extractors.xlsx.XlsxExtractor",
			
			# PowerPoint
			"application/vnd.openxmlformats-officedocument.presentationml.presentation":
				"huf.ai.knowledge.extractors.pptx.PptxExtractor",
			"pptx": "huf.ai.knowledge.extractors.pptx.PptxExtractor",
			".pptx": "huf.ai.knowledge.extractors.pptx.PptxExtractor",
			
			# Text
			"text/plain": "huf.ai.knowledge.extractors.text.TextExtractor",
			"txt": "huf.ai.knowledge.extractors.text.TextExtractor",
			".txt": "huf.ai.knowledge.extractors.text.TextExtractor",
			
			# Markdown
			"text/markdown": "huf.ai.knowledge.extractors.text.TextExtractor",
			"md": "huf.ai.knowledge.extractors.text.TextExtractor",
			".md": "huf.ai.knowledge.extractors.text.TextExtractor",
			"markdown": "huf.ai.knowledge.extractors.text.TextExtractor",
			
			# HTML
			"text/html": "huf.ai.knowledge.extractors.html.HTMLExtractor",
			"html": "huf.ai.knowledge.extractors.html.HTMLExtractor",
			".html": "huf.ai.knowledge.extractors.html.HTMLExtractor",
			"htm": "huf.ai.knowledge.extractors.html.HTMLExtractor",
			".htm": "huf.ai.knowledge.extractors.html.HTMLExtractor",
			
			# CSV
			"text/csv": "huf.ai.knowledge.extractors.csv_extractor.CSVExtractor",
			"csv": "huf.ai.knowledge.extractors.csv_extractor.CSVExtractor",
			".csv": "huf.ai.knowledge.extractors.csv_extractor.CSVExtractor",

			# URL
			"url": "huf.ai.knowledge.extractors.url.URLExtractor",
		}
		
		if file_type in _IMAGE_TYPES or file_type.lstrip(".") in _IMAGE_TYPES:
			return ImageExtractor()

		import frappe
		extractor_path = extractors.get(file_type, extractors["text/plain"])
		try:
			return frappe.get_attr(extractor_path)()
		except Exception:
			# Fallback to text extractor if specific extractor fails
			return frappe.get_attr(extractors["text/plain"])()
