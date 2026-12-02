"""Local storage names are the scrubbed source name, so two names can claim one path."""

import frappe
from frappe import _

LOCAL_FILE_TYPES = {"sqlite_fts", "sqlite_vec", "sqlite_hybrid", "zvec", "faiss"}


def sources_sharing_storage(name: str) -> list[str]:
	"""Other existing Knowledge Sources whose scrubbed name equals this one's."""
	scrubbed = frappe.scrub(name)
	return [n for n in frappe.get_all("Knowledge Source", pluck="name") if n != name and frappe.scrub(n) == scrubbed]


def check_storage_name(doc) -> None:
	"""Reject a NEW source whose storage name another source already uses."""
	if not doc.is_new():
		return
	clash = sources_sharing_storage(doc.name or "")
	if clash:
		frappe.throw(
			_("The name '{0}' is too similar to the existing source '{1}'. Please choose a different name.").format(
				doc.name, clash[0]
			)
		)


def owns_local_files(snapshot: dict) -> bool:
	"""False when another source still claims the same local file names."""
	return not sources_sharing_storage(snapshot["name"])


def is_local_storage(snapshot: dict) -> bool:
	config = snapshot.get("config") or {}
	return snapshot.get("knowledge_type") in LOCAL_FILE_TYPES or bool(config.get("persist_directory"))
