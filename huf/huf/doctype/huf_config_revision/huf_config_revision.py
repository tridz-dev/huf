# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Huf Config Revision: one row per applied revision of a config bundle.

Written by the config engine after a successful apply. It keeps the manifests that were applied, so
rolling back means applying an earlier revision's manifests again.
"""

from frappe.model.document import Document


class HufConfigRevision(Document):
	pass
