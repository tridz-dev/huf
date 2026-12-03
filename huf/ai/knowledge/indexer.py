"""Knowledge ingestion and indexing pipeline."""

import json
import os

import frappe
from frappe import _
from frappe.utils import now_datetime

from huf.ai.decision.service import run_policy
from huf.ai.decision.types import DecisionOrigin, DecisionStatus
from .backends import get_backend
from .lifecycle import reindex_on_edit
from .ingestion.source_stats import update_source_stats
from .ingestion import direct as direct_ingestion
from .ingestion.ocr import apply_ocr_fallback, has_text
from .pages import chunk_metadata
from .extractors import ExtractedText, TextExtractor
from .ingestion.embedding_usage import pop_usage, stored_error
from .ingestion.usage import record_embedding_usage


def _build_backend_config(source) -> dict:
	"""Build configuration dict for backend initialization.

	Includes chunking settings for all backends and adds embedding
	configuration for vector backends.
	"""
	config = {
		"chunk_size": source.chunk_size,
		"chunk_overlap": source.chunk_overlap,
	}

	if source.knowledge_type in ("sqlite_vec", "sqlite_hybrid", "chroma", "pgvector", "redis", "zvec", "weaviate", "faiss", "pinecone", "qdrant", "elasticsearch", "opensearch"):

		config["embedding_model"] = source.embedding_model
		config["vector_dimension"] = source.vector_dimension
		config["embedding_provider"] = getattr(source, "embedding_provider", None)

	if source.knowledge_type == "chroma":
		chroma_mode = getattr(source, "chroma_mode", "File") or "File"
		if chroma_mode == "Server":
			config["host"] = getattr(source, "chroma_host", None) or "localhost"
			config["port"] = int(getattr(source, "chroma_port", None) or 8000)
			config["ssl"] = bool(getattr(source, "chroma_ssl", False))

		else:
			from frappe.utils import get_files_path

			files_path = get_files_path(is_private=True)
			safe_name = frappe.scrub(source.name)
			config["persist_directory"] = os.path.join(files_path, "knowledge", f"{safe_name}_chroma")

	if source.knowledge_type == "pgvector":
		config.update(
			{
				"connection_mode": getattr(source, "pgvector_connection_mode", None) or "External PostgreSQL",
				"table_name": getattr(source, "pgvector_table_name", None) or "huf_knowledge_vectors",
				"distance_metric": getattr(source, "pgvector_distance_metric", None) or "cosine",
				"index_type": getattr(source, "pgvector_index_type", None) or "hnsw",
				"host": getattr(source, "pgvector_host", None) or "localhost",
				"port": int(getattr(source, "pgvector_port", None) or 5432),
				"database": getattr(source, "pgvector_database", None),
				"user": getattr(source, "pgvector_user", None),
				"password": source.get_password("pgvector_password"),
				"sslmode": getattr(source, "pgvector_sslmode", None) or "prefer",
			}
		)

	# Merge backend-specific advanced config; core fields above take precedence.
	from huf.huf.doctype.knowledge_source.advanced_secrets import full_advanced_config

	advanced_config = full_advanced_config(source)
	try:
		advanced_values = json.loads(advanced_config) if isinstance(advanced_config, str) else advanced_config
	except json.JSONDecodeError:
		advanced_values = {}

	if isinstance(advanced_values, dict):
		for key, value in advanced_values.items():
			if key not in config:
				config[key] = value

	return config


def _apply_ingestion_decision_tags(source, chunk_data: list) -> None:
	"""Apply decision-based tags to chunks during ingestion.

	Args:
		source: Knowledge Source document
		chunk_data: List of chunk dictionaries to be indexed

	Note:
		- Tags are applied to chunk metadata in-place
		- Failures never block indexing (logged but not raised)
		- Respects source.ingestion_decision_mode: Off/Shadow/Enforce
		- In Shadow mode: decisions are logged only, chunks not modified
		- In Enforce mode: decision results are written to chunk metadata
	"""
	if not source.ingestion_decision_policy or source.ingestion_decision_mode == "Off":
		return

	try:
		policy_name = source.ingestion_decision_policy
		mode = source.ingestion_decision_mode
		tag_field = source.ingestion_tag_field or "decision_tag"

		for chunk in chunk_data:
			try:
				# Run decision with chunk text as state
				result = run_policy(
					policy=policy_name,
					mode=mode,
					surface="knowledge_ingestion",
					state={"text": chunk.get("text", "")},
					origin=DecisionOrigin(
						origin_type="knowledge_ingestion",
						owner_user=frappe.session.user,
					),
				)

				# In Enforce mode, store the decision result in metadata
				if mode == "Enforce" and result.response:
					# Extract the first answer (typically there's one question per policy)
					answers = result.response.answers
					if answers:
						# Get the first answer's value
						first_answer = next(iter(answers.values()))
						chunk["metadata"][tag_field] = str(first_answer.value)

				# In both Shadow and Enforce modes, log the decision call if persisted
				if result.decision_call:
					frappe.logger().debug(
						f"Knowledge ingestion decision: {result.decision_call}, "
						f"chunk={chunk.get('chunk_index')}, mode={mode}"
					)

			except Exception as e:
				# Never block indexing on decision failures
				frappe.logger().warning(
					f"Decision tagging failed for chunk {chunk.get('chunk_index')}: {e!s}"
				)
				continue

	except Exception as e:
		# Log but never raise
		frappe.logger().warning(f"Knowledge ingestion decision tagging failed: {e!s}")


def process_knowledge_input(knowledge_input: str, skip_lock: bool = False) -> dict:
	"""
	Process a single knowledge input and add to index.

	This function is designed to run in a background job.
	"""
	doc = frappe.get_doc("Knowledge Input", knowledge_input)
	source = frappe.get_doc("Knowledge Source", doc.knowledge_source)

	# Acquire the per-source lock FIRST so lock contention is distinguishable
	# from real failures: a busy lock must return "busy" without touching the
	# input status or the source status (a busy lock is not an Error).
	lock_key = f"knowledge_index_{source.name}"
	if not skip_lock and not frappe.cache().set(lock_key, 1, ex=300, nx=True):
		return {"status": "busy", "knowledge_input": knowledge_input}
	owns_lock = not skip_lock

	try:
		# Update status
		doc.status = "Processing"
		doc.save(ignore_permissions=True)
		frappe.db.commit()

		try:
			# Update source status
			if source.status != "Indexing" and source.status != "Rebuilding":
				source.status = "Indexing"
				source.save(ignore_permissions=True)
				frappe.db.commit()

			# Malware scan BEFORE any extractor touches the file
			quarantined = _scan_before_extract(doc)
			if quarantined:
				# Do not leave the source stuck in "Indexing" after a quarantine.
				if source.status != "Rebuilding":
					source.status = "Ready"
					source.save(ignore_permissions=True)
					from .hooks import recompute_source_status

					recompute_source_status(source.name)
					frappe.db.commit()
				return quarantined

			# Run the ingestion pipeline (extract -> preprocess -> chunk -> enrich).
			# With no configured stages this is the legacy extract + chunk flow.
			pdoc, config_hash = _run_ingestion_pipeline(doc, source)
			extracted = pdoc  # exposes .character_count like the old ExtractedText
			chunk_data = _build_chunk_data(doc, pdoc)

			# Apply decision-based tagging to chunks (after chunking, before embedding)
			_apply_ingestion_decision_tags(source, chunk_data)

			# Initialize backend and add chunks
			pop_usage()  # only this input's embeddings are billed to the source
			backend_class = get_backend(source.knowledge_type)
			backend = backend_class()
			backend.initialize(source.name, _build_backend_config(source))

			# Delete existing chunks for this input (for reprocessing)
			backend.delete_chunks(doc.name)

			# Add new chunks
			chunks_added = backend.add_chunks(chunk_data)
			embed_usage = pop_usage()
			_write_parents(source, doc, pdoc)

			# Update input status
			reindex_on_edit.save_indexed(
				doc,
				chunks_added,
				extracted.character_count,
				now_datetime(),
				extra={"pipeline_config_hash": config_hash, "stage_trace": json.dumps(pdoc.trace)},
			)

			# Update source stats
			update_source_stats(source, backend)

			# Update source status to Ready if not rebuilding
			if source.status != "Rebuilding":
				source.status = "Ready"
				source.last_indexed_at = now_datetime()
				source.save(ignore_permissions=True)
				from .hooks import recompute_source_status

				recompute_source_status(source.name)

			record_embedding_usage(source.name, embed_usage)  # SQL increment, after the saves
			frappe.db.commit()
			reindex_on_edit.finish_or_rerun(doc.name)

			return {
				"status": "success",
				"chunks_created": chunks_added,
				"character_count": extracted.character_count,
			}

		finally:
			if owns_lock:
				frappe.cache().delete(lock_key)
				owns_lock = False

	except Exception as e:
		if reindex_on_edit.is_edit_conflict(e):
			if owns_lock:  # conflict on the Processing save: free the lock for the rerun
				frappe.cache().delete(lock_key)
			reindex_on_edit.handle_edit_conflict(doc)
			return {"status": "edited", "knowledge_input": knowledge_input}
		frappe.db.rollback()

		doc.reload()
		doc.status = "Error"
		plain = stored_error(e, source.vector_dimension)
		doc.error_message = plain
		if getattr(e, "trace", None):
			doc.stage_trace = json.dumps(e.trace)
		doc.save(ignore_permissions=True)

		source.reload()
		source.status = "Error"
		source.error_message = plain
		source.save(ignore_permissions=True)

		frappe.db.commit()

		frappe.log_error(title=frappe.get_traceback(), message=f"Knowledge Input Processing Error: {doc.name}")

		return {
			"status": "error",
			"error": plain,
		}


def process_single_input(knowledge_input: str, wait_seconds: int = 240, poll_seconds: int = 5) -> dict:
	"""Single-file path: like process_knowledge_input, but waits out a busy
	per-source lock (a bulk batch or another upload on the same source)
	instead of leaving the input Pending forever. Gives up with a visible
	Error so the user can Reprocess."""
	import time

	deadline = time.monotonic() + wait_seconds
	started_at = now_datetime()
	while True:
		result = process_knowledge_input(knowledge_input)
		if result.get("status") != "busy":
			# A run that wrote nothing is Skipped / No Text, and Web/Text runs leave an ingestion record.
			direct_ingestion.mark_no_text(knowledge_input, result)
			direct_ingestion.record_direct_ingestion(knowledge_input, result, started_at)
			return result
		if time.monotonic() >= deadline:
			frappe.db.set_value(
				"Knowledge Input",
				knowledge_input,
				{
					"status": "Error",
					"error_message": _("Knowledge source is busy indexing other items; please Reprocess later"),
				},
			)
			frappe.db.commit()
			return {"status": "error", "error": "busy"}
		time.sleep(poll_seconds)


def rebuild_knowledge_index(knowledge_source: str) -> dict:
	"""
	Rebuild entire index for a knowledge source.

	This function is designed to run in a background job.
	"""
	source = frappe.get_doc("Knowledge Source", knowledge_source)

	try:
		# Acquire exclusive lock
		lock_key = f"knowledge_index_{source.name}"
		if not frappe.cache().set(lock_key, 1, ex=600, nx=True):
			frappe.throw(_("Another indexing operation is in progress"))

		try:
			source.status = "Rebuilding"
			source.save(ignore_permissions=True)
			frappe.db.commit()

			# Initialize backend and clear
			backend_class = get_backend(source.knowledge_type)
			backend = backend_class()
			backend.initialize(source.name, _build_backend_config(source))
			backend.clear()
			from .parent_store import delete_parents_for_source

			delete_parents_for_source(source.name)

			# Reset all input statuses
			frappe.db.sql(
				"""
				UPDATE `tabKnowledge Input`
				SET status = 'Pending', chunks_created = 0
				WHERE knowledge_source = %s
			""",
				source.name,
			)
			frappe.db.commit()

			# Process each input
			inputs = frappe.get_all(
				"Knowledge Input", filters={"knowledge_source": source.name}, pluck="name"
			)

			total_chunks = 0
			for input_name in inputs:
				result = process_knowledge_input(input_name, skip_lock=True)
				if result.get("status") == "success":
					total_chunks += result.get("chunks_created", 0)

			# Update source status
			update_source_stats(source, backend)
			source.reload()
			source.status = "Ready"
			source.last_indexed_at = now_datetime()
			source.save(ignore_permissions=True)
			frappe.db.commit()

			return {
				"status": "success",
				"total_chunks": total_chunks,
				"inputs_processed": len(inputs),
			}

		finally:
			frappe.cache().delete(lock_key)

	except Exception as e:
		frappe.db.rollback()

		source.reload()
		source.status = "Error"
		source.error_message = stored_error(e, None)
		source.save(ignore_permissions=True)
		frappe.db.commit()

		frappe.log_error(title=frappe.get_traceback(), message=f"Knowledge Index Rebuild Error: {source.name}")

		return {
			"status": "error",
			"error": source.error_message,
		}


def _run_ingestion_pipeline(doc, source):
	"""Execute the source's configured stages. Returns ``(PipelineDoc, config_hash)``."""
	from .pipeline.base import PipelineChunk, StageContext
	from .pipeline.runner import chunking_signature, compute_pipeline_hash, resolve_stages, run_pipeline

	chunk_size = source.chunk_size or 512
	chunk_overlap = source.chunk_overlap or 50
	specs = resolve_stages(getattr(source, "pipeline_stages", None))
	ctx = StageContext(source=source, input_doc=doc, chunk_size=chunk_size, chunk_overlap=chunk_overlap)

	def default_extract(pdoc):
		extracted = _extract_text(doc)
		pdoc.text = extracted.text
		pdoc.title = extracted.title
		pdoc.metadata = extracted.metadata
		pdoc.character_count = extracted.character_count

	def default_chunk(pdoc):
		# A blank extraction (scanned PDF, empty page) must index nothing: the splitter
		# would otherwise return one whitespace chunk and the input would read "Ready".
		if not has_text(pdoc.text):
			return
		from .chunkers.registry import chunker_key_for_source, get_chunker
		from .pipeline.base import PipelineChunk

		key = chunker_key_for_source(source)
		out = get_chunker(key).chunk(
			pdoc.text,
			chunk_size=chunk_size,
			chunk_overlap=chunk_overlap,
			parent_size=getattr(source, "parent_chunk_size", None) or 2048,
			child_size=getattr(source, "child_chunk_size", None) or 512,
			child_overlap=0,
			scope=doc.name,
		)
		pdoc.parents = out.parents
		for c in out.chunks:
			pdoc.chunks.append(
				PipelineChunk(c.text, c.chunk_index, c.char_start, c.char_end, dict(c.metadata))
			)

	pdoc = run_pipeline(specs, ctx, default_extract, default_chunk)
	return pdoc, compute_pipeline_hash(specs, chunk_size, chunk_overlap, chunking_signature(source))


def _write_parents(source, doc, pdoc) -> None:
	from . import parent_store

	if pdoc.parents:
		offsets = (pdoc.metadata or {}).get("page_offsets")
		rows = parent_store.parent_rows(pdoc.parents, offsets)
		parent_store.write_parents(source.name, doc.name, rows)
	else:
		# Sentence strategy (or strategy switched back): leave no stale parents.
		parent_store.delete_parents_for_input(doc.name)


def _input_metadata(doc) -> dict:
	"""Per-input business metadata (``metadata_json``) as a dict; invalid values are ignored."""
	from .metadata_schema import RESERVED_KEYS

	raw = doc.get("metadata_json")
	if not raw:
		return {}
	try:
		data = json.loads(raw) if isinstance(raw, str) else raw
	except ValueError:
		return {}
	if not isinstance(data, dict):
		return {}
	return {k: v for k, v in data.items() if str(k).lower() not in RESERVED_KEYS}


def _build_chunk_data(doc, pdoc) -> list[dict]:
	title = (doc.get("title") or "").strip() or pdoc.title or doc.file_name
	input_meta = _input_metadata(doc)
	chunk_data = []
	for chunk in pdoc.chunks:
		metadata = chunk_metadata(pdoc.metadata, chunk.char_start, chunk.char_end)
		if chunk.metadata:
			metadata = {**(metadata or {}), **chunk.metadata}
		if input_meta:
			# Business metadata wins over extracted values; reserved keys are
			# rejected at validation so it cannot clobber page/offset fields.
			metadata = {**(metadata or {}), **input_meta}
		chunk_data.append(
			{
				"input_id": doc.name,
				"input_type": doc.input_type,
				"source_title": title,
				"chunk_index": chunk.chunk_index,
				"text": chunk.text,
				"char_start": chunk.char_start,
				"char_end": chunk.char_end,
				"metadata": metadata,
			}
		)
	return chunk_data


def _scan_before_extract(doc) -> dict | None:
	"""ClamAV gate for File inputs. Returns a result dict when the input was
	quarantined, raises when blocked (fail-closed), None to continue."""
	if doc.input_type != "File":
		return None
	from .security import malware

	cfg = malware.get_config()
	if not cfg["enabled"]:
		return None
	file_doc = frappe.get_doc("File", {"file_url": doc.file})
	verdict, result = malware.check_file(file_doc.get_full_path(), cfg)
	doc.scanned_at = now_datetime()
	if verdict == "quarantine":
		doc.scan_status = "Suspicious"
		doc.scan_signature = (result.signature or "")[:140]
		doc.status = "Skipped"
		doc.skip_reason = "Quarantined"
		doc.error_message = None
		doc.save(ignore_permissions=True)
		frappe.db.commit()
		frappe.log_error(
			title="Knowledge Input quarantined",
			message=f"{doc.name}: signature {result.signature}",
		)
		return {"status": "quarantined", "signature": result.signature}
	if verdict == "block":
		doc.scan_status = "Scan Error"
		doc.save(ignore_permissions=True)
		frappe.db.commit()
		raise frappe.ValidationError(
			_("Malware scan unavailable and fail mode is closed: {0}").format(result.error or "scanner error")
		)
	doc.scan_status = "Clean" if result.status == "clean" else "Scan Error"
	doc.save(ignore_permissions=True)
	return None


def _extract_text(doc) -> ExtractedText:
	"""Extract text from a Knowledge Input document."""
	if doc.input_type == "Text":
		return ExtractedText(
			text=doc.text,
			title="Pasted Text",
			character_count=len(doc.text or ""),
		)

	elif doc.input_type == "File":
		# Get file path
		file_doc = frappe.get_doc("File", {"file_url": doc.file})
		file_path = file_doc.get_full_path()

		# Get appropriate extractor
		extractor = TextExtractor.get_extractor(doc.file_type)
		extracted = extractor.extract(file_path)
		# Scanned PDFs have no text layer: read them with the OCR model when one exists.
		return apply_ocr_fallback(extracted, file_doc.name, doc.file_type, doc.file_name)

	elif doc.input_type == "URL":
			extractor = TextExtractor.get_extractor("url")
			return extractor.extract(doc.url)
	
	else:
		frappe.throw(_("Unsupported input type: {0}").format(doc.input_type))
