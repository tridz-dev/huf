"""Permission-checked image proxy for image-indexed Knowledge Inputs.

Access is decided by read permission on the Knowledge Source and the Knowledge
Input, not on the private File, so source readers need no File access and File
permissions stay as they are. No public links, no raw private file URLs.
"""

import os

import frappe
from frappe import _

SERVE_EXTS = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
MAX_IMAGE_BYTES = 10 * 1024 * 1024
IMAGE_ENDPOINT = "/api/method/huf.ai.knowledge.api.images.get_image"


def image_url(input_name: str, page: int | None = None) -> str:
	from urllib.parse import quote

	url = f"{IMAGE_ENDPOINT}?knowledge_input={quote(str(input_name), safe='')}"
	return f"{url}&page={int(page)}" if page else url


def can_read_image(input_name: str) -> bool:
	"""True when the user may read both the Input and its Knowledge Source."""
	row = frappe.db.get_value("Knowledge Input", input_name, ["knowledge_source"], as_dict=True)
	if not row:
		return False
	return bool(
		frappe.has_permission("Knowledge Source", "read", doc=row.knowledge_source)
		and frappe.has_permission("Knowledge Input", "read", doc=input_name)
	)


@frappe.whitelist()
def get_image(knowledge_input: str, page: int = 1):
	"""Stream the image of an image-indexed input (``page`` is accepted for URL stability)."""
	if not can_read_image(knowledge_input):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	inp = frappe.get_doc("Knowledge Input", knowledge_input)
	source = frappe.get_doc("Knowledge Source", inp.knowledge_source)
	if not source.get("index_images") or inp.input_type != "File" or not inp.file:
		frappe.throw(_("Not found"), frappe.DoesNotExistError)
	file_doc = frappe.get_doc("File", {"file_url": inp.file})  # intentionally no File permission check
	path = file_doc.get_full_path()
	ext = os.path.splitext(path)[1].lower()
	if ext not in SERVE_EXTS or not os.path.isfile(path) or os.path.getsize(path) > MAX_IMAGE_BYTES:
		frappe.throw(_("Not found"), frappe.DoesNotExistError)
	with open(path, "rb") as f:
		content = f.read()
	frappe.local.response.filename = os.path.basename(path)
	frappe.local.response.filecontent = content
	frappe.local.response.type = "download"
	frappe.local.response.display_content_as = "inline"
