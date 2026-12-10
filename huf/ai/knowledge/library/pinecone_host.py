"""Optional custom Pinecone host (Pinecone Local emulator or a private endpoint)."""

import re
from urllib.parse import urlsplit

import frappe
from frappe import _

_HOSTNAME = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$")


def normalize_pinecone_host(raw) -> str | None:
	"""Return ``scheme://host[:port]`` or None when unset. Throws on anything else.

	A bare ``host:port`` gets ``https://``; only http/https schemes are accepted, with no
	credentials, path, query or fragment.
	"""
	if raw is None or (isinstance(raw, str) and not raw.strip()):
		return None
	if not isinstance(raw, str):
		frappe.throw(_("Pinecone host must be text"), frappe.ValidationError)
	text = raw.strip()
	if not re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", text):
		if "://" in text or text.startswith("/") or "@" in text:
			frappe.throw(_("Pinecone host must look like host:port or https://host:port"), frappe.ValidationError)
		text = "https://" + text
	try:
		parts = urlsplit(text)
		port = parts.port
	except ValueError:
		frappe.throw(_("Pinecone host has an invalid port"), frappe.ValidationError)
	if parts.scheme not in ("http", "https"):
		frappe.throw(_("Pinecone host must use http or https"), frappe.ValidationError)
	if parts.username or parts.password or parts.query or parts.fragment or parts.path not in ("", "/"):
		frappe.throw(_("Pinecone host must be just a host name and optional port"), frappe.ValidationError)
	name = parts.hostname or ""
	if not (_HOSTNAME.match(name) or (parts.netloc.startswith("[") and ":" in name)):
		frappe.throw(_("Pinecone host is not a valid host name"), frappe.ValidationError)
	if port is not None and not (1 <= port <= 65535):
		frappe.throw(_("Pinecone host port must be between 1 and 65535"), frappe.ValidationError)
	return f"{parts.scheme}://{parts.netloc}"


def index_host_for(control_host: str | None, described_host: str | None) -> str | None:
	"""Index data-plane host: the one Pinecone reported.

	A configured plain-http control host (Pinecone Local) wins over the SDK's ``https://``; otherwise the
	control host's scheme is added only when the reported host has none.
	"""
	if not described_host or not control_host:
		return described_host
	control_scheme = control_host.split("://", 1)[0]
	if "://" in described_host:
		if control_scheme == "http" and described_host.startswith("https://"):
			return "http://" + described_host[len("https://"):]
		return described_host
	return f"{control_host.split('://', 1)[0]}://{described_host}"


def check_index_name_in_config(knowledge_type, config) -> None:
	"""For a Pinecone source, throw the plain rule message when ``config`` (dict or JSON text) names an invalid index."""
	import json

	if knowledge_type != "pinecone":
		return

	from huf.ai.knowledge.backends.pinecone_backend import INDEX_NAME_RULE_MESSAGE, is_valid_index_name

	config = config or {}
	if isinstance(config, str):
		try:
			config = json.loads(config or "{}")
		except ValueError:
			return
	if not is_valid_index_name((config or {}).get("pinecone_index_name")):
		frappe.throw(_(INDEX_NAME_RULE_MESSAGE))
