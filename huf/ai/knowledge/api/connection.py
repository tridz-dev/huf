"""Test the search-database connection from the create dialog, before anything is saved."""

import json
import time
from types import SimpleNamespace

import frappe
from frappe import _
from frappe.utils import strip_html

from huf.ai.knowledge.api.secret_mask import PLACEHOLDER, is_secret_key, is_server_key
from huf.ai.knowledge.api.safe_input import parse_int_arg, parse_json_arg, run_with_deadline
from huf.ai.knowledge.backends import get_backend
from huf.ai.knowledge.indexer import _build_backend_config
from huf.ai.knowledge.library.allowlist import fresh_allowed_hosts
from huf.ai.knowledge.library.external_errors import database_reason
from huf.ai.knowledge.library.reasons import friendly_reason
from huf.ai.knowledge.library.readonly_probes import PROBES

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
# Advanced keys that name a server (see ``secret_mask.is_server_key``) get the same host check as the typed host fields.
# Backends whose server comes from an advanced key; a blank one means localhost, so it is always checked.
HOST_KEY_BY_TYPE = {"weaviate": "weaviate_host", "redis": "redis_host", "couchbase": "couchbase_connection_string"}
TIMED_OUT = "The server did not answer in time. Check the address and that it is reachable."
BLOCKED = "That host is not allowed. Use a public database address, or ask an administrator to allow it."
ALLOWLIST_KEY = "huf_knowledge_allowed_hosts"


def _blocked_message() -> str:
	"""Generic text for everyone; System Managers also get the exact setting and command."""
	try:
		is_admin = "System Manager" in frappe.get_roles()
	except Exception:  # noqa: BLE001 - no session: stay generic
		is_admin = False
	if not is_admin:
		return BLOCKED
	site = getattr(frappe.local, "site", None) or "<site>"
	return (
		f"That host is not allowed. To trust it, add it to the site config key {ALLOWLIST_KEY}: "
		f"bench --site {site} set-config -p {ALLOWLIST_KEY} '[\"127.0.0.1\"]'"
	)


def _readonly_probe(ktype: str, config: dict) -> tuple[bool, str] | None:
	"""Check the server with list/heartbeat calls only. Returns None for types without a read-only probe.

	Initializing a backend creates its collection/class/index, which must not happen on a
	customer's server just because someone pressed Test connection.
	"""
	if ktype == "weaviate":
		import weaviate

		host = config.get("weaviate_host") or "localhost"
		key = (config.get("weaviate_api_key") or "").strip()
		kwargs = {
			"http_host": host, "http_port": int(config.get("weaviate_port") or 8080), "http_secure": False,
			"grpc_host": host, "grpc_port": int(config.get("weaviate_grpc_port") or 50051), "grpc_secure": False,
		}
		if key:
			kwargs["auth_credentials"] = weaviate.auth.AuthApiKey(key)
		client = weaviate.connect_to_custom(**kwargs)
		try:
			if not client.is_ready():
				return False, "Weaviate server not ready"
			client.collections.list_all()
			return True, "Healthy"
		finally:
			client.close()
	if ktype == "chroma":
		import chromadb

		client = chromadb.HttpClient(host=config["host"], port=config["port"], ssl=config.get("ssl", False))
		client.heartbeat()
		return True, "Healthy"
	if ktype in PROBES:
		return PROBES[ktype](config)
	if ktype == "pinecone":
		from pinecone import Pinecone

		key = (config.get("pinecone_api_key") or "").strip()
		if not key:
			frappe.throw(_("Pinecone API key is required"))
		from huf.ai.knowledge.backends.pinecone_backend import INDEX_NAME_RULE_MESSAGE, is_valid_index_name
		from huf.ai.knowledge.library.pinecone_host import normalize_pinecone_host

		# Name check first: no network call for an invalid index name.
		if not is_valid_index_name(config.get("pinecone_index_name")):
			frappe.throw(_(INDEX_NAME_RULE_MESSAGE))
		host = normalize_pinecone_host(config.get("pinecone_host"))
		Pinecone(api_key=key, **({"host": host} if host else {})).list_indexes()
		return True, "Healthy"
	return None


def _discard_probe_artifacts(backend) -> None:
	"""Remove the collection/index the probe itself created (Qdrant, Elasticsearch). Never raises."""
	for name in ("discard_created_collection", "discard_created_index"):
		fn = getattr(type(backend), name, None)
		if fn is None:
			continue
		try:
			fn(backend)
		except Exception:  # noqa: BLE001 - cleanup must not change the test result
			pass


def _allowed_hosts() -> set[str]:
	"""Hosts an administrator trusts even if they are private (site_config ``huf_knowledge_allowed_hosts``)."""
	raw = frappe.conf.get("huf_knowledge_allowed_hosts") or []
	if isinstance(raw, str):
		raw = [h for h in raw.replace(",", " ").split() if h]
	raw = [*raw, *fresh_allowed_hosts()]  # the file is read fresh, so set-config needs no restart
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
	return is_server_key(key)


def _plain(raw: str) -> str:
	"""Known causes get their plain sentence; anything else a connection-specific fallback (never raw text)."""
	msg = friendly_reason(raw, source=True)
	return GENERIC if msg.startswith("Search is unavailable") else msg


@frappe.whitelist(methods=["POST"])
def test_connection(values) -> dict:
	"""Connect with the typed settings and report ``{ok, ms, message}``. Never echoes raw errors."""
	if not frappe.has_permission("Knowledge Source", "create"):
		frappe.throw(_("Not permitted to create knowledge sources"), frappe.PermissionError)
	v = parse_json_arg(values, _("values"), kind=dict, default={})
	ktype = v.get("knowledge_type")
	if not ktype or not isinstance(ktype, str):
		frappe.throw(_("Choose a search database first"))
	if ktype in LOCAL_TYPES or (ktype == "chroma" and (v.get("chroma_mode") or "File") != "Server"):
		return {"ok": True, "ms": 0, "message": ""}
	hosts = []
	for field in ("chroma_host", "pgvector_host"):
		if v.get(field) is not None and not isinstance(v.get(field), str):
			frappe.throw(_("{0} must be text").format(field), frappe.ValidationError)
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
		adv = parse_json_arg(adv, _("advanced_config"), kind=dict, default={})
	adv = {k: val for k, val in (adv or {}).items() if k not in PATH_KEYS} if isinstance(adv, dict) else {}
	# A hidden-secret placeholder is never a real key: never send it (or look up a stored key) for a typed server.
	adv = {k: ("" if is_secret_key(k) and isinstance(val, str) and PLACEHOLDER in val else val) for k, val in adv.items()}
	if ktype in HOST_KEY_BY_TYPE and adv.get(HOST_KEY_BY_TYPE[ktype]) is not None:
		if not isinstance(adv[HOST_KEY_BY_TYPE[ktype]], str):
			frappe.throw(_("{0} must be text").format(HOST_KEY_BY_TYPE[ktype]), frappe.ValidationError)
	if ktype in HOST_KEY_BY_TYPE:
		hosts.append(adv.get(HOST_KEY_BY_TYPE[ktype]))
	hosts += [val for k, val in adv.items() if _names_server(k) and isinstance(val, str)]
	if not all(host_allowed(h) for h in hosts):
		return {"ok": False, "ms": 0, "message": _blocked_message()}
	src = SimpleNamespace(
		name=PROBE_SOURCE,
		chunk_size=parse_int_arg(v.get("chunk_size"), "chunk_size", 512, 1, 100000),
		chunk_overlap=parse_int_arg(v.get("chunk_overlap"), "chunk_overlap", 50, 0, 100000),
		get_password=lambda _f, _p=password: _p,
		**{f: v.get(f) for f in FIELDS if f not in ("chunk_size", "chunk_overlap", "advanced_config")},
		advanced_config=json.dumps(adv),
	)
	started = time.monotonic()
	try:
		def probe():
			config = _build_backend_config(src)
			probed = _readonly_probe(ktype, {**adv, **config})
			if probed is not None:
				return probed
			backend = get_backend(ktype)()
			try:
				backend.initialize(PROBE_SOURCE, config)
				return backend.health_check() if hasattr(backend, "health_check") else (True, "")
			finally:
				_discard_probe_artifacts(backend)

		ok, _detail = run_with_deadline(probe)
		message = "" if ok else _plain(_detail)
	except TimeoutError:
		ok, message = False, TIMED_OUT
	except frappe.ValidationError as exc:
		# frappe.throw text is written for people (e.g. "Pinecone API key is required"), so it is safe to show.
		frappe.clear_messages()
		ok, message = False, strip_html(str(exc))[:200] or GENERIC
	except Exception as exc:  # noqa: BLE001 - surfaced as a friendly sentence
		frappe.clear_messages()
		ok, message = False, (database_reason(exc) if ktype == "pgvector" else None) or _plain(str(exc))
	return {"ok": bool(ok), "ms": int((time.monotonic() - started) * 1000), "message": message}
