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
# Advanced keys that name a server; they get the same host check as the typed host fields.
URL_KEYS = {"host", "hostname", "url", "endpoint", "redis_url", "connection_string", "dsn", "uri"}
# Backends whose server comes from an advanced key; a blank one means localhost, so it is always checked.
HOST_KEY_BY_TYPE = {"weaviate": "weaviate_host", "redis": "redis_host"}
BLOCKED = "That host is not allowed. Use a public database address, or ask an administrator to allow it."


def _allowed_hosts() -> set[str]:
	"""Hosts an administrator trusts even if they are private (site_config ``huf_knowledge_allowed_hosts``)."""
	raw = frappe.conf.get("huf_knowledge_allowed_hosts") or []
	if isinstance(raw, str):
		raw = [h for h in raw.replace(",", " ").split() if h]
	return {str(h).strip().lower() for h in raw if str(h).strip()}


def host_allowed(host: str | None) -> bool:
	"""True if ``host`` (a name, IP, or URL) is on the admin allowlist or resolves only to public addresses."""
	from huf.ai.http_handler import validate_url

	host = (host or "").strip() or "localhost"
	if "://" in host:
		from urllib.parse import urlparse

		parsed = urlparse(host)
		url, name = host, (parsed.hostname or "")
	else:
		name = host.rsplit("@", 1)[-1]
		name = name[1:].split("]")[0] if name.startswith("[") else name.split(":")[0]
		url = f"https://{name}"
	if name.lower() in _allowed_hosts():
		return True
	return bool(name) and validate_url(url)[0]


def _names_server(key: str) -> bool:
	return key in URL_KEYS or key.endswith(("_host", "_url", "_uri", "_endpoint"))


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
	hosts = []
	if ktype == "chroma":
		hosts.append(v.get("chroma_host"))
	if (
		ktype == "pgvector"
		and (v.get("pgvector_connection_mode") or "External PostgreSQL") == "External PostgreSQL"
	):
		hosts.append(v.get("pgvector_host"))
	password = v.get("pgvector_password") or ""
	adv = v.get("advanced_config")
	if isinstance(adv, str):
		adv = frappe.parse_json(adv) if adv.strip() else {}
	adv = {k: val for k, val in (adv or {}).items() if k not in PATH_KEYS} if isinstance(adv, dict) else {}
	if ktype in HOST_KEY_BY_TYPE:
		hosts.append(adv.get(HOST_KEY_BY_TYPE[ktype]))
	hosts += [val for k, val in adv.items() if _names_server(k) and isinstance(val, str)]
	if not all(host_allowed(h) for h in hosts):
		return {"ok": False, "ms": 0, "message": BLOCKED}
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
