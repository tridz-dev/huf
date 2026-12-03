"""Validate Automation Trigger attachment selectors and resolve readable event files."""

from collections import defaultdict
from itertools import chain

import frappe
from frappe import _

ATTACH_FIELDS = {"Attach", "Attach Image"}


def serialize_selectors(triggers):
	names = [row["name"] for row in triggers if row["trigger_type"] == "Doc Event"]
	selectors = defaultdict(list)
	if names:
		for row in frappe.get_all(
			"Automation Trigger Attachment",
			filters={"parent": ["in", names], "parenttype": "Automation Trigger", "parentfield": "file_attachments"},
			fields=["parent", "source_type", "field_name", "child_table"],
			order_by="idx asc",
		):
			selectors[row.pop("parent")].append(row)
	for trigger in triggers:
		if trigger["trigger_type"] == "Doc Event":
			trigger["file_attachments"] = selectors[trigger["name"]]
	return triggers


def apply_selectors(doc, values):
	selectors = values.get("file_attachments")
	if selectors is not None:
		doc.set("file_attachments", normalize_selectors(doc.trigger_type, doc.reference_doctype, selectors))
		return True
	if values.get("reference_doctype") is not None and doc.get("file_attachments"):
		normalize_selectors(doc.trigger_type, doc.reference_doctype, doc.file_attachments)
	return False


def normalize_selectors(trigger_type, reference_doctype, rows):
	if not isinstance(rows, (list, tuple)):
		frappe.throw(_("File attachments must be a list of field selectors."))
	if not rows:
		return []
	if trigger_type != "Doc Event" or not reference_doctype:
		frappe.throw(_("File attachments require a Doc Event trigger and a reference DocType."))
	meta = frappe.get_meta(reference_doctype)
	result = []
	for row in rows:
		if not hasattr(row, "get"):
			frappe.throw(_("Invalid file attachment selector."))
		field_name = row.get("field_name")
		source_type = row.get("source_type")
		child_table = row.get("child_table")
		field_meta = _selector_meta(meta, source_type, child_table)
		field = field_meta.get_field(field_name) if field_meta and isinstance(field_name, str) else None
		if not field or field.fieldtype not in ATTACH_FIELDS:
			frappe.throw(_("File attachment selectors must name an attachment field."))
		result.append({
			"source_type": source_type, "field_name": field_name,
			"child_table": child_table if source_type == "Child Table Field" else None,
		})
	return result


def readable_event_files(rows, event_doc, user):
	if not user or user == "Guest" or frappe.session.user != user or not frappe.db.get_value("User", user, "enabled"):
		return []
	doctype, name = event_doc.get("doctype"), event_doc.get("name")
	if not doctype or not name or not frappe.db.exists(doctype, name):
		return []
	if not frappe.has_permission(doctype, "read", doc=name, user=user):
		return []

	meta = frappe.get_meta(doctype)
	readable = set(meta.get_permitted_fieldnames(user=user, permission_type="read"))
	urls = dict.fromkeys(chain.from_iterable(_readable_urls(row, event_doc, meta, readable, user) for row in rows))
	files = []
	for url in urls:
		if not url.startswith(("/files/", "/private/files/")):
			continue
		for file_id in frappe.get_all("File", filters={"file_url": url}, pluck="name", order_by="name asc"):
			if frappe.has_permission("File", "read", doc=file_id, user=user):
				files.append((file_id, url))
				break
	return files


def _selector_meta(meta, source_type, child_table):
	if source_type == "DocField":
		return meta
	if source_type == "Child Table Field" and isinstance(child_table, str):
		table = meta.get_field(child_table)
		if table and table.fieldtype == "Table" and table.options:
			return frappe.get_meta(table.options)
	return None


def _readable_urls(row, event_doc, meta, readable, user):
	source_type = row.get("source_type")
	field_name = row.get("field_name")
	child_table = row.get("child_table")
	field_meta = _selector_meta(meta, source_type, child_table)
	field = field_meta.get_field(field_name) if field_meta and isinstance(field_name, str) else None
	if not field or field.fieldtype not in ATTACH_FIELDS:
		return []
	if source_type == "DocField":
		url = event_doc.get(field_name)
		return [url] if field_name in readable and isinstance(url, str) else []
	table = meta.get_field(child_table)
	# Frappe's permitted field names exclude Table fields. A level-zero
	# table follows the source document read permission checked above.
	if table.permlevel and table.permlevel not in meta.get_permlevel_access("read", user=user):
		return []
	if field_name not in field_meta.get_permitted_fieldnames(
		parenttype=meta.name, user=user, permission_type="read",
	):
		return []
	return [child[field_name] for child in event_doc.get(child_table) or []
		if isinstance(child, dict) and isinstance(child.get(field_name), str)]
