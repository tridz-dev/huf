# Copyright (c) 2025, Huf and contributors
# For license information, please see license.txt

import hashlib
import os
import frappe
from frappe.model.document import Document
from frappe import _
from huf.ai.runtime.queues import KIND_KNOWLEDGE, enqueue_job

from huf.ai.knowledge.lifecycle.reindex_on_edit import mark_updating, queue_if_edited


class KnowledgeInput(Document):
	def validate(self):
		self.validate_source_writable()
		self.validate_input()
		self.validate_metadata()
		self.compute_source_hash()
		self.check_duplicate()
		mark_updating(self)

	def on_update(self):
		queue_if_edited(self)
	
	def validate_metadata(self):
		"""Validate metadata_json against the source schema; reserved keys always rejected."""
		from huf.ai.knowledge.api.metadata import get_schema
		from huf.ai.knowledge.metadata_schema import MetadataSchemaError, validate_metadata

		if not self.metadata_json:
			return
		schema, enforce = get_schema(self.knowledge_source) if self.knowledge_source else ([], False)
		try:
			clean = validate_metadata(self.metadata_json, schema, enforce=enforce)
		except MetadataSchemaError as exc:
			frappe.throw(_("Invalid metadata: {0}").format(exc))
		import json

		self.metadata_json = json.dumps(clean, sort_keys=True, default=str)

	def validate_source_writable(self):
		"""Read-only sources (e.g. external_http) hold no local content, so inputs make no sense."""
		if not self.knowledge_source or not self.is_new():
			return
		ktype = frappe.db.get_value("Knowledge Source", self.knowledge_source, "knowledge_type")
		if ktype == "external_http":
			frappe.throw(_("External HTTP knowledge sources are read-only; content is managed by the remote service"))
		if ktype == "external_mcp":
			frappe.throw(_("External MCP knowledge sources are read-only; content is managed by the MCP server"))

	def validate_input(self):
		if self.input_type == "File" and not self.file:
			frappe.throw(_("File is required for File input type"))
		elif self.input_type == "Text" and not self.text:
			frappe.throw(_("Text content is required for Text input type"))
		elif self.input_type == "URL":
			if not self.url:
				frappe.throw(_("URL is required for URL input type"))
			from huf.ai.http_handler import validate_url
			is_valid, error_msg = validate_url(self.url)
			if not is_valid:
				frappe.throw(_("Invalid URL: {0}").format(error_msg))
	
	def compute_source_hash(self):
		"""Compute SHA-256 hash for deduplication."""
		content = ""
		if self.input_type == "File" and self.file:
			# Hash the file URL as we can't read content during validate
			content = self.file
		elif self.input_type == "Text":
			content = self.text or ""
		elif self.input_type == "URL":
			content = self.url or ""
		
		if content:
			self.source_hash = hashlib.sha256(content.encode()).hexdigest()
	
	def check_duplicate(self):
		"""Check if this content already exists in the knowledge source."""
		# Bulk ingestion bypasses the hard throw: dedup there is the bulk
		# runner's job (see huf/ai/knowledge/bulk_runner.py).
		if getattr(frappe.flags, "huf_bulk_ingestion", False):
			return
		if self.source_hash and not self.is_new():
			return
			
		if self.source_hash:
			existing = frappe.db.exists("Knowledge Input", {
				"knowledge_source": self.knowledge_source,
				"source_hash": self.source_hash,
				"name": ("!=", self.name or "")
			})
			if existing:
				frappe.throw(_("This content already exists in the knowledge source"))
	
	def before_save(self):
		if not self.status:
			self.status = "Pending"
		
		# Extract file metadata
		if self.input_type == "File" and self.file:
			try:
				file_doc = frappe.get_doc("File", {"file_url": self.file})
				self.file_name = file_doc.file_name
				self.file_type = file_doc.file_type or self.get_file_type_from_name(file_doc.file_name)
			except (frappe.DoesNotExistError, AttributeError):
				pass
	
	def get_file_type_from_name(self, filename):
		"""Infer file type from extension."""
		ext_map = {
			".pdf": "application/pdf",
			".txt": "text/plain",
			".md": "text/markdown",
			".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
			".doc": "application/msword",
			".html": "text/html",
			".htm": "text/html",
			".json": "application/json",
			".csv": "text/csv",
		}
		_, ext = os.path.splitext(filename.lower())
		return ext_map.get(ext, "application/octet-stream")
	
	def after_insert(self):
		"""Queue processing after insert."""
		# Bulk ingestion rows are processed by the bulk runner; no auto-enqueue.
		if getattr(frappe.flags, "huf_bulk_ingestion", False):
			return
		self.queue_processing()
	
	def queue_processing(self):
		"""Queue the input for processing."""
		from huf.ai.knowledge.indexer import process_single_input

		enqueue_job(
			KIND_KNOWLEDGE,
			process_single_input,
			knowledge_input=self.name,
			job_id=f"process_input_{self.name}",
			deduplicate=True,
			enqueue_after_commit=True,
		)


@frappe.whitelist()
def reprocess_input(knowledge_input: str):
	"""Reprocess a failed or pending input."""
	doc = frappe.get_doc("Knowledge Input", knowledge_input)
	doc.status = "Pending"
	doc.error_message = None
	doc.save()
	doc.queue_processing()
	
	return {"status": "queued", "message": _("Input has been queued for reprocessing")}
