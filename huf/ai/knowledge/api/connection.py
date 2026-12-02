"""Test the search-database connection from the create dialog, before anything is saved."""

import json
import time
from types import SimpleNamespace

import frappe
from frappe import _
from frappe.utils import strip_html

from huf.ai.knowledge.backends import get_backend
from huf.ai.knowledge.indexer import _build_backend_config
from huf.ai.knowledge.library.reasons import friendly_reason

PROBE_SOURCE = "connectiontest"
GENERIC = "Could not connect. Check the connection details and try again."
FIELDS = (
	"knowledge_type embedding_model vector_dimension embedding_provider chroma_mode chroma_host chroma_port chroma_ssl "
	"pgvector_connection_mode pgvector_table_name pgvector_distance_metric pgvector_index_type pgvector_host "
	"pgvector_port pgvector_database pgvector_user pgvector_sslmode advanced_config chunk_size chunk_overlap"
).split()
# Stored in this site's private files: nothing to connect to, and probing would create files on disk.
LOCAL_TYPES = {"sqlite_fts", "sqlite_vec", "sqlite_hybrid", "faiss", "zvec"}
# Advanced keys that would point a probe at a local path instead of a server.
PATH_KEYS = {"persist_directory", "db_path", "path", "persist_dir"}


def _plain(raw: str) -> str:
	"""Known causes get their plain sentence; anything else a connection-specific fallback (never raw text)."""
	msg = friendly_reason(raw, source=True)
	return GENERIC if msg.startswith("Search is unavailable") else msg


@frappe.whitelist(methods=["POST"])
def test_connection(values) -> dict:
	"""Connect with the typed settings and report ``{ok, ms, message}``. Never echoes raw errors."""
	if not frappe.has_permission("Knowledge Source", "create"):
		frappe.throw(_("Not permitted to create knowledge sources"), frappe.PermissionError)
	v = frappe.parse_json(values) if isinstance(values, str) else (values or {})
	ktype = v.get("knowledge_type")
	if not ktype:
		frappe.throw(_("Choose a search database first"))
	if ktype in LOCAL_TYPES or (ktype == "chroma" and (v.get("chroma_mode") or "File") != "Server"):
		return {"ok": True, "ms": 0, "message": ""}
	password = v.get("pgvector_password") or ""
	adv = v.get("advanced_config")
	if isinstance(adv, str):
		adv = frappe.parse_json(adv) if adv.strip() else {}
	adv = {k: val for k, val in (adv or {}).items() if k not in PATH_KEYS} if isinstance(adv, dict) else {}
	src = SimpleNamespace(
		name=PROBE_SOURCE,
		chunk_size=int(v.get("chunk_size") or 512),
		chunk_overlap=int(v.get("chunk_overlap") or 50),
		get_password=lambda _f, _p=password: _p,
		**{f: v.get(f) for f in FIELDS if f not in ("chunk_size", "chunk_overlap", "advanced_config")},
		advanced_config=json.dumps(adv),
	)
	started = time.monotonic()
	try:
		backend = get_backend(ktype)()
		backend.initialize(PROBE_SOURCE, _build_backend_config(src))
		ok, _detail = backend.health_check() if hasattr(backend, "health_check") else (True, "")
		message = "" if ok else _plain(_detail)
	except frappe.ValidationError as exc:
		# frappe.throw text is written for people (e.g. "Pinecone API key is required"), so it is safe to show.
		frappe.clear_messages()
		ok, message = False, strip_html(str(exc))[:200] or GENERIC
	except Exception as exc:  # noqa: BLE001 - surfaced as a friendly sentence
		frappe.clear_messages()
		ok, message = False, _plain(str(exc))
	return {"ok": bool(ok), "ms": int((time.monotonic() - started) * 1000), "message": message}
