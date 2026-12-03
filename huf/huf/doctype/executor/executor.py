# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class Executor(Document):
	def validate(self):
		from huf.ai.runtime import executors

		executors.validate_executor(self)

	def has_permission(self, permission_type=None, verbose=False):
		from huf.ai.runtime import executors

		return executors.has_doc_permission(self, frappe.session.user, permission_type)


def get_permission_query_conditions(user=None):
	from huf.ai.runtime import executors

	return executors.permission_query_conditions(user or frappe.session.user)


def has_permission(doc, ptype=None, user=None):
	from huf.ai.runtime import executors

	return executors.has_doc_permission(doc, user or frappe.session.user, ptype)
