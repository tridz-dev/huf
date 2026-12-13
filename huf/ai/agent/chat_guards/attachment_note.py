"""Text sent to the model in place of an image attachment the run user cannot read."""

ATTACHMENT_NOT_ACCESSIBLE_NOTE = (
	"[Note: an attached image could not be read because you do not have access to it. "
	"Tell the user the attachment was not accessible.]"
)


def inaccessible_image_part() -> dict:
	"""Log that an image was skipped for permissions and return the note part sent instead."""
	import frappe

	frappe.logger("huf").warning("Image attachment not readable by the run user; not embedded")
	return {"type": "text", "text": ATTACHMENT_NOT_ACCESSIBLE_NOTE}
