"""What the current user may read through the document tools: DocType, record and field checks."""

import frappe


def _type_read_allowed(doctype: str, meta=None) -> bool:
    """Doctype-level read check, to run before any record is looked up.

    A child table has no permission of its own without a parent, so it is
    left to the record-level check.
    """
    if meta is not None and meta.istable:
        return True
    return bool(frappe.has_permission(doctype, "read"))


def _readable_name(doctype: str, name_or_filters):
    """The record's name if it exists and may be read, else None (the caller cannot tell which)."""
    name = frappe.db.exists(doctype, name_or_filters) if name_or_filters else None
    if name and frappe.has_permission(doctype, "read", doc=name):
        return name
    return None


def _unreadable_fields(doc, fieldnames) -> list:
    """The given fields whose permission level the current user may not read."""
    if frappe.session.user == "Administrator":
        return []
    levels = doc.get_permlevel_access("read")
    fields = [doc.meta.get_field(name) for name in fieldnames]
    return [df.fieldname for df in fields if df and df.permlevel and df.permlevel not in levels]


def _permitted_values(doc, filters, fieldname) -> dict:
    """The Get Value answer for a user: the document check of ``handle_get_document``, for named fields."""
    doc.check_permission()
    values = doc.as_dict()
    # A filter on a field the user may not read would tell its value by matching or not.
    if isinstance(filters, dict) and (
        any(key not in values for key in filters) or _unreadable_fields(doc, filters)
    ):
        return _read_denied(doc.doctype)

    names = list(fieldname) if isinstance(fieldname, (list, tuple)) else [fieldname]
    unknown = [name for name in names if name not in values and not doc.meta.get_field(name)]
    if unknown:
        return {"success": False, "error": f"{doc.doctype} has no field(s): {', '.join(map(str, unknown))}"}
    withheld = _unreadable_fields(doc, names)
    if len(withheld) == len(names):
        return {
            "success": False,
            "error": f"You do not have permission to read the field(s): {', '.join(withheld)}",
        }

    doc.apply_fieldlevel_read_permissions()
    values = doc.as_dict()
    result = {"success": True, "value": [values.get(name) for name in names]}
    if not isinstance(fieldname, (list, tuple)):
        result["value"] = result["value"][0]
    if withheld:
        result["withheld_fields"] = withheld
    return result


def _read_denied(doctype: str) -> dict:
    """One answer for a missing record and a forbidden one."""
    return {
        "success": False,
        "error": f"You do not have read permission on {doctype}, or no matching record exists",
    }
