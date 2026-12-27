from frappe.model.document import Document


class ChannelSentMessage(Document):
	"""The text of a message a sandbox gateway sent (the Graph API keeps none), so a conversation can show both sides."""
