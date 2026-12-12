# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""MCP Published Capability (T07-PR10): a Procedure, Flow or Agent an owner publishes to
the external MCP gateway with a declared schema and authorized clients.

This registry only records *what* is published. It never grants access: the gateway
(T07-PR11) re-checks the target permission as the calling user on every call.
"""

import json
import re

import frappe
from frappe import _
from frappe.model.document import Document

from huf.ai.external.published.schema import (
	TARGET_DOCTYPES,
	SchemaValidationError,
	compute_schema_version,
	derive_input_schema,
	validate_schema,
)

KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,62}[a-z0-9]$|^[a-z0-9]$")
PUBLISHER_ROLE = "System Manager"  # "Huf Admin" maps to System Manager (huf.permissions)


class MCPPublishedCapability(Document):
	def _validate_links(self):
		# Frappe checks Dynamic Links before before_validate/validate, so the doctype that
		# target_name points at must be set first.
		self.target_doctype = TARGET_DOCTYPES.get(self.target_type)
		super()._validate_links()

	def validate(self):
		self._require_publisher()
		self._validate_key()
		self._validate_target()
		self._validate_schemas()
		self._validate_visibility()
		self._validate_approval()
		if (self.max_calls_per_hour or 0) < 0:
			frappe.throw(_("Max Calls Per Hour cannot be negative"))

	def _require_publisher(self):
		if frappe.session.user == "Administrator" or frappe.flags.in_install or frappe.flags.in_patch:
			return
		if PUBLISHER_ROLE not in frappe.get_roles():
			frappe.throw(
				_("Only a Huf Admin or System Manager can publish capabilities"), frappe.PermissionError
			)

	def _validate_key(self):
		self.capability_key = (self.capability_key or "").strip()
		if not KEY_RE.match(self.capability_key):
			frappe.throw(_("Capability Key must be a lowercase slug of a-z, 0-9, '_', '.', '-' (max 64)"))

	def _validate_target(self):
		doctype = TARGET_DOCTYPES.get(self.target_type)
		if not doctype:
			frappe.throw(_("Invalid Target Type"))
		self.target_doctype = doctype
		if not frappe.db.exists(doctype, self.target_name):
			frappe.throw(_("{0} {1} does not exist").format(doctype, self.target_name))
		if not frappe.has_permission(doctype, "read", doc=self.target_name):
			frappe.throw(
				_("You cannot read {0} {1}").format(doctype, self.target_name), frappe.PermissionError
			)

	def _validate_schemas(self):
		try:
			input_schema = validate_schema(self.input_schema, label="Input Schema")
			output_schema = validate_schema(self.output_schema, label="Output Schema", require_object=False)
			if input_schema is None:
				input_schema = derive_input_schema(self.target_type, self.target_name)
		except SchemaValidationError as e:
			frappe.throw(_(str(e)))
		self.input_schema = json.dumps(input_schema, indent=1)
		self.output_schema = json.dumps(output_schema, indent=1) if output_schema else None
		self.schema_version = compute_schema_version(input_schema, output_schema)

	def _validate_visibility(self):
		if self.visibility == "Role" and not self.allowed_roles:
			frappe.throw(_("Add at least one Allowed Role for Role visibility"))
		seen = set()
		for row in self.allowed_roles or []:
			if row.role in seen:
				frappe.throw(_("Duplicate role {0}").format(row.role))
			seen.add(row.role)
		clients = set()
		for row in self.clients or []:
			key = (row.client_type, row.client_ref)
			if key in clients:
				frappe.throw(_("Duplicate client {0}").format(row.client_ref))
			clients.add(key)

	def _validate_approval(self):
		if self.requires_approval == "Per Policy" and not self.approval_policy:
			frappe.throw(_("Approval Policy is required when Requires Approval is Per Policy"))
		if self.requires_approval != "Per Policy":
			self.approval_policy = None
