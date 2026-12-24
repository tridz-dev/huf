import inspect
import json
from typing import Callable

import frappe
from frappe import client
from frappe import _

from huf.ai.tools.functions import (
    get_documents,
    create_documents,
    update_documents,
    delete_documents,
    submit_document,
    cancel_document,
    get_value,
    set_value,
    get_report_result,
    attach_file_to_document,
    send_email,
)
from huf.ai.transaction import commit_if_background
from huf.ai.tools.doctype_guard import _check_doctype_allowed
from huf.ai.tools.numeric_fields import coerce_numeric_values

logger = frappe.logger("huf")

# Get List tool limit resolution: an agent (or a compromised/careless
# upstream) requesting an unbounded or huge limit must not be able to make
# a single tool call pull the whole table. default_limit applies when no
# limit (or a non-positive one) is given; hard_cap bounds any requested
# limit regardless of how large the caller asks for.
default_limit = 20
hard_cap = 500


_INTERNAL_CONTEXT_KEYS = frozenset({"conversation_id", "agent_run_id", "agent_name", "call_id"})


def _strip_internal_keys(values: dict, doctype: str | None = None, meta=None) -> dict:
    """Drop harness-injected context keys so they are never saved or echoed to the LLM.

    Only keys the harness recorded in ``_huf_injected_keys`` are dropped as injected.
    A context-named key the model sent itself is kept when it is a real field of the
    target doctype (e.g. Agent.agent_name) and dropped otherwise.
    """
    injected = set(values.get("_huf_injected_keys") or ())
    if meta is None and doctype:
        meta = frappe.get_meta(doctype)
    out = {}
    for k, v in values.items():
        if k == "_huf_injected_keys" or k in injected:
            continue
        if k in _INTERNAL_CONTEXT_KEYS and not (meta is not None and meta.get_field(k)):
            continue
        out[k] = v
    return out


def _numeric_field_error(doctype: str, values: dict) -> str | None:
    """Reject (or coerce in place) non-numeric values for numeric fields; see numeric_fields."""
    return coerce_numeric_values(doctype, values)


def _not_found(doctype: str, document_id) -> str:
    return (
        f"No {doctype} record with id '{document_id}' exists. "
        "Look up valid ids with the list/get tool first."
    )


def wrap_frappe_function(func: Callable) -> Callable:
    """
    Wrap a Frappe function to handle exceptions

    Args:
        func: Function to wrap

    Returns:
        Callable: Wrapped function
    """

    def wrapper(*args, **kwargs):
        try:
            result = func(*args, **kwargs)

            if hasattr(result, "as_dict") and callable(getattr(result, "as_dict", None)):
                result = result.as_dict()

            elif isinstance(result, list) and result:
                result = [item.as_dict() if callable(getattr(item, "as_dict", None)) else item for item in result]

            return {"success": True, "result": result}
        except Exception as e:
            logger.warning(f"Wrapped function {func.__name__} failed: {e!s}\n{frappe.get_traceback()}")
            return {"success": False, "error": str(e)}

    wrapper.__name__ = func.__name__
    wrapper.__doc__ = func.__doc__
    wrapper.__module__ = func.__module__
    wrapper.__signature__ = inspect.signature(func)

    return wrapper


def _sanitize_for_doctype(doctype: str, data: dict) -> dict:
    """Keep only valid fields for doctype and sanitize child tables."""
    try:
        meta = frappe.get_meta(doctype)
        valid_fields = {df.fieldname for df in meta.fields}
        cleaned = {}

        for key, value in (data or {}).items():
            if key not in valid_fields:
                continue

            df = meta.get_field(key)
            if df.fieldtype == "Table":
                if isinstance(value, list):
                    cleaned[key] = [
                        _sanitize_for_doctype(df.options, row)
                        for row in value
                        if isinstance(row, dict)
                    ]
            else:
                cleaned[key] = value

        return cleaned
    except (frappe.DoesNotExistError, frappe.ValidationError, frappe.PermissionError, ValueError, KeyError, TypeError):
        # Defensive fallback: if meta lookup fails, return original data unchanged.
        return data or {}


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


# Standard CRUD function generators
def create_get_function(doctype: str) -> Callable:
    """
    Create a get function for a doctype

    Args:
        doctype: DocType name

    Returns:
        Callable: Function to get a document
    """

    def get_doc(name: str, **kwargs):
        """
        Get a document

        Args:
            name: Name of the document

        Returns:
            dict: Document data
        """
        doc = client.get(doctype, name)
        return doc

    get_doc.__name__ = f"get_{doctype.lower().replace(' ', '_')}"
    get_doc.__doc__ = f"Get a {doctype} document"

    return wrap_frappe_function(get_doc)


def create_create_function(doctype: str) -> Callable:
    """
    Create a function to create a document

    Args:
        doctype: DocType name

    Returns:
        Callable: Function to create a document
    """

    def create_doc(**kwargs):
        """
        Create a document

        Args:
            **kwargs: Document fields

        Returns:
            dict: Created document
        """
        # the pinned doctype goes last: the arguments are model-controlled
        doc = frappe.get_doc({**kwargs, "doctype": doctype})
        doc.insert()
        return doc

    create_doc.__name__ = f"create_{doctype.lower().replace(' ', '_')}"
    create_doc.__doc__ = f"Create a {doctype} document"

    return wrap_frappe_function(create_doc)


def create_update_function(doctype: str) -> Callable:
    """
    Create a function to update a document

    Args:
        doctype: DocType name

    Returns:
        Callable: Function to update a document
    """

    def update_doc(name: str, **kwargs):
        """
        Update a document

        Args:
            name: Name of the document
            **kwargs: Fields to update

        Returns:
            dict: Updated document
        """
        doc = frappe.get_doc(doctype, name)

        for key, value in kwargs.items():
            if key != "doctype" and hasattr(doc, key):
                setattr(doc, key, value)

        doc.save()
        return doc

    update_doc.__name__ = f"update_{doctype.lower().replace(' ', '_')}"
    update_doc.__doc__ = f"Update a {doctype} document"

    return wrap_frappe_function(update_doc)


def create_delete_function(doctype: str) -> Callable:
    """
    Create a function to delete a document

    Args:
        doctype: DocType name

    Returns:
        Callable: Function to delete a document
    """

    def delete_doc(name: str):
        """
        Delete a document

        Args:
            name: Name of the document

        Returns:
            dict: Result of deletion
        """
        frappe.delete_doc(doctype, name)
        return {"message": f"{doctype} {name} deleted successfully"}

    delete_doc.__name__ = f"delete_{doctype.lower().replace(' ', '_')}"
    delete_doc.__doc__ = f"Delete a {doctype} document"

    return wrap_frappe_function(delete_doc)


def create_list_function(doctype: str) -> Callable:
    """
    Create a function to list documents

    Args:
        doctype: DocType name

    Returns:
        Callable: Function to list documents
    """

    def list_docs(
        filters: dict = None, fields: list = None, limit: int = 100, order_by: str = "modified desc"
    ):
        """
        List documents

        Args:
            filters: Filters to apply
            fields: Fields to return
            limit: Maximum number of documents to return
            order_by: Order by clause

        Returns:
            list: List of documents
        """
        if not fields:
            fields = ["name", "modified"]

        limit_page_length = min(limit or default_limit, hard_cap)

        result = frappe.get_list(
            doctype, filters=filters, fields=fields, limit_page_length=limit_page_length, order_by=order_by
        )

        return result

    list_docs.__name__ = f"list_{doctype.lower().replace(' ', '_')}"
    list_docs.__doc__ = f"List {doctype} documents"

    return wrap_frappe_function(list_docs)


# Built-in handlers for standard function types

def handle_create_document(reference_doctype=None, ignore_permissions=False, **kwargs):
    """
    Create a new document

    Args:
        reference_doctype (str): DocType of the document
        ignore_permissions (bool): Bypass permission checks (used for allowed Guest tools)
        **kwargs: Fields of the document

    Returns:
        dict: Created document data
    """
    try:
        if not reference_doctype:
            return {"success": False, "error": "No reference doctype provided."}

        _meta, _guard_err = _check_doctype_allowed(reference_doctype)
        if _guard_err:
            return json.loads(_guard_err)

        if not frappe.db.exists("DocType", reference_doctype):
            return {"success": False, "error": f"DocType '{reference_doctype}' does not exist."}

        if not ignore_permissions and not frappe.has_permission(reference_doctype, "create"):
            return {
                "success": False,
                "error": f"You do not have permission to create {reference_doctype}",
                "permission_denied": True
            }

        # Support both flat kwargs and a "doc" wrapper {"doc": {"field": "value"}}
        if "doc" in kwargs and isinstance(kwargs["doc"], dict):
            doc_fields = dict(kwargs.pop("doc"))
            # the marker is harness-only: a model-nested one must never replace it
            doc_fields.pop("_huf_injected_keys", None)
            injected = [k for k in (kwargs.get("_huf_injected_keys") or ()) if k not in doc_fields]
            if "_huf_injected_keys" in kwargs:
                kwargs["_huf_injected_keys"] = injected
            kwargs.update(doc_fields)

        # the checked doctype goes last: a "doctype" argument must not replace it
        kwargs = _strip_internal_keys(kwargs, reference_doctype, _meta)
        _num_err = _numeric_field_error(reference_doctype, kwargs)
        if _num_err:
            return {"success": False, "error": _num_err}
        doc = frappe.get_doc({**kwargs, "doctype": reference_doctype})
        doc.insert(ignore_permissions=ignore_permissions)

        # Return a concise dictionary to prevent polluting the LLM context with a huge document payload
        result_dict = {"name": doc.name, "creation": str(doc.creation)}

        return {"success": True, "result": result_dict, "message": f"{reference_doctype} created"}
    except (frappe.DoesNotExistError, frappe.PermissionError, frappe.ValidationError, ValueError, KeyError) as e:
        return {"success": False, "error": str(e)}
    except Exception as e:
        # Boundary exception handler: tool contract requires returning JSON error to LLM
        logger.warning(f"handle_create_document failed: {e!s}\n{frappe.get_traceback()}")
        return {"success": False, "error": str(e)}


def handle_delete_document(document_id=None, reference_doctype=None, ignore_permissions=False, **kwargs):
    """
    Delete a document

    Args:
        document_id (str): ID of the document
        reference_doctype (str): DocType of the document
        ignore_permissions (bool): Bypass permission checks

    Returns:
        dict: Deletion result
    """
    try:
        if not reference_doctype:
            reference_doctype = frappe.flags.get("current_function_doctype")

        if not reference_doctype:
            return {"success": False, "error": "No reference doctype provided."}

        _meta, _guard_err = _check_doctype_allowed(reference_doctype)
        if _guard_err:
            return json.loads(_guard_err)

        if not frappe.db.exists(reference_doctype, document_id):
            return {"success": False, "error": _not_found(reference_doctype, document_id)}

        # Pre-check delete permission
        if not ignore_permissions and not frappe.has_permission(reference_doctype, "delete", doc=document_id):
            return {
                "success": False,
                "error": f"You do not have delete permission on {reference_doctype} {document_id}",
                "permission_denied": True
            }

        frappe.delete_doc(reference_doctype, document_id, ignore_permissions=ignore_permissions)

        return {"success": True, "message": f"{reference_doctype} {document_id} deleted"}
    except (frappe.DoesNotExistError, frappe.PermissionError, frappe.ValidationError, ValueError, KeyError) as e:
        return {"success": False, "error": str(e)}
    except Exception as e:
        # Boundary exception handler: tool contract requires returning JSON error to LLM
        logger.warning(f"handle_delete_document failed: {e!s}\n{frappe.get_traceback()}")
        return {"success": False, "error": str(e)}


def handle_get_list(
    filters=None, fields=None, limit=0, order_by="modified desc", reference_doctype=None, **kwargs
):
    """
    Get a list of documents from a doctype

    Args:
        filters (dict): Filters to apply
        fields (list): Fields to include in the result
        limit (int): Maximum number of documents to return
        order_by (str): Order by clause
        reference_doctype (str): DocType to get list from (provided by function configuration)

    Returns:
        list: List of documents
    """

    try:
        if not reference_doctype:
            reference_doctype = frappe.flags.get("current_function_doctype")

        if not reference_doctype:
            return {
                "success": False,
                "error": "No reference doctype provided. Please specify a valid DocType.",
            }

        _meta, _guard_err = _check_doctype_allowed(reference_doctype, read_only=True)
        if _guard_err:
            return json.loads(_guard_err)

        if not frappe.db.exists("DocType", reference_doctype):
            return {"success": False, "error": f"DocType '{reference_doctype}' does not exist."}

        meta = frappe.get_meta(reference_doctype)
        valid_fields = ["name", "creation", "modified", "modified_by", "owner", "docstatus"]
        for df in meta.fields:
            valid_fields.append(df.fieldname)

        if not fields:
            fields = ["name", "modified"]

        filtered_fields = []
        invalid_fields = []
        for field in fields:
            if field in valid_fields:
                filtered_fields.append(field)
            else:
                invalid_fields.append(field)

        if invalid_fields:
            warning = f"Fields {', '.join(invalid_fields)} do not exist in DocType '{reference_doctype}' and were ignored."

            if not filtered_fields:
                filtered_fields = ["name", "modified"]
        else:
            warning = None

        if filters and isinstance(filters, dict):
            cleaned_filters = {}
            invalid_filter_fields = []

            for key, value in filters.items():
                base_field = key.split()[0] if " " in key else key

                if base_field in valid_fields:
                    cleaned_filters[key] = value
                else:
                    invalid_filter_fields.append(base_field)

            if invalid_filter_fields:
                filters = cleaned_filters

                filter_warning = f"Filter fields {', '.join(invalid_filter_fields)} do not exist in DocType '{reference_doctype}' and were ignored."
                warning = f"{warning}\n{filter_warning}" if warning else filter_warning

        limit_page_length = min(int(limit) if limit and int(limit) > 0 else default_limit, hard_cap)
        ignore_permissions = kwargs.get("ignore_permissions", False)

        result = frappe.get_list(
            reference_doctype,
            filters=filters,
            fields=filtered_fields,
            limit_page_length=limit_page_length,
            order_by=order_by,
            ignore_permissions=ignore_permissions,
        )

        import datetime

        for item in result:
            for key, value in item.items():
                if isinstance(value, (datetime.datetime, datetime.date, datetime.time)):
                    item[key] = str(value)

        response = {"success": True, "result": result}

        if warning:
            response["warning"] = warning

        response["valid_fields"] = valid_fields[:20]
        if len(valid_fields) > 20:
            response["valid_fields_note"] = f"Showing first 20 of {len(valid_fields)} available fields"

        return response
    except Exception as e:
        logger.warning(f"handle_get_list failed: {e!s}\n{frappe.get_traceback()}")
        return {"success": False, "error": str(e)}


def handle_update_document(document_id=None, data=None, reference_doctype=None, ignore_permissions=False, **kwargs):
    """
    Update a document in the database
    """
    if data is not None:
        data = {k: v for k, v in dict(data).items() if k != "_huf_injected_keys"}
    if data is None:
        data = {}
        for key, value in kwargs.items():
            if key not in ["document_id", "reference_doctype", "ignore_permissions"]:
                data[key] = value

    if not reference_doctype:
        reference_doctype = frappe.flags.get("current_function_doctype")

    if not reference_doctype:
        return {"success": False, "error": "No reference doctype provided."}

    _meta, _guard_err = _check_doctype_allowed(reference_doctype)
    if _guard_err:
        return json.loads(_guard_err)

    data = _strip_internal_keys(
        {key: value for key, value in data.items() if key != "doctype"}, reference_doctype, _meta
    )

    if not frappe.db.exists(reference_doctype, document_id):
        return {"success": False, "error": _not_found(reference_doctype, document_id)}

    _num_err = _numeric_field_error(reference_doctype, data)
    if _num_err:
        return {"success": False, "error": _num_err}

    if not ignore_permissions and not frappe.has_permission(reference_doctype, "write", doc=document_id):
        return {
            "success": False,
            "error": f"You do not have write permission on {reference_doctype} {document_id}",
            "permission_denied": True
        }

    try:
        doc = frappe.get_doc(reference_doctype, document_id)

        for field, value in data.items():
            doc.set(field, value)

        doc.save(ignore_permissions=ignore_permissions)
        commit_if_background()

        # Build a concise result dict
        result_dict = {"name": doc.name, "modified": str(doc.modified)}
        # Add the fields that were updated so the LLM has explicit confirmation
        for field in data.keys():
            result_dict[field] = getattr(doc, field, data.get(field))

        return {
            "success": True,
            "result": result_dict,
            "message": f"{reference_doctype} {document_id} updated successfully.",
        }
    except (frappe.DoesNotExistError, frappe.PermissionError, frappe.ValidationError, ValueError, KeyError) as e:
        return {"success": False, "error": str(e)}
    except Exception as e:
        # Boundary exception handler: tool contract requires returning JSON error to LLM
        logger.warning(f"handle_update_document failed: {e!s}\n{frappe.get_traceback()}")
        return {"success": False, "error": str(e)}


def handle_get_document(document_id=None, reference_doctype=None, **filters):
    """
    Enhanced Get Document handler.
    Allows fetching by any field (like email, mobile_no, etc.) instead of only document_id.
    """

    try:
        if not reference_doctype:
            reference_doctype = frappe.flags.get("current_function_doctype")

        if not reference_doctype:
            return {"success": False, "error": "No reference doctype provided."}

        _meta, _guard_err = _check_doctype_allowed(reference_doctype, read_only=True)
        if _guard_err:
            return json.loads(_guard_err)

        if not frappe.db.exists("DocType", reference_doctype):
            return {"success": False, "error": f"DocType '{reference_doctype}' does not exist."}

        if not _type_read_allowed(reference_doctype, _meta):
            return _read_denied(reference_doctype)

        if document_id:
            doc_name = document_id
        else:
            valid_fields = [f.fieldname for f in frappe.get_meta(reference_doctype).fields]
            applied_filters = {k: v for k, v in filters.items() if k in valid_fields and v}

            if not applied_filters:
                return {"success": False, "error": "No valid filter fields provided to find the document."}

            doc_name = frappe.db.get_value(reference_doctype, applied_filters, "name")

        doc_name = _readable_name(reference_doctype, doc_name)
        if not doc_name:
            return _read_denied(reference_doctype)

        doc = frappe.get_doc(reference_doctype, doc_name)
        doc.check_permission()
        doc.apply_fieldlevel_read_permissions()

        return {
            "success": True,
            "result": doc.as_dict(),
            "message": f"{reference_doctype} '{doc_name}' fetched successfully",
        }

    except (frappe.DoesNotExistError, frappe.PermissionError, frappe.ValidationError, ValueError, KeyError) as e:
        return {"success": False, "error": str(e)}
    except Exception as e:
        # Boundary exception handler: tool contract requires returning JSON error to LLM
        logger.warning(f"handle_get_document failed: {e!s}\n{frappe.get_traceback()}")
        return {"success": False, "error": str(e)}


def handle_get_documents(reference_doctype: str = None, document_ids: list = None, **kwargs):
    """
    Get multiple documents by ID for a DocType.
    """
    try:
        if not reference_doctype:
            reference_doctype = frappe.flags.get("current_function_doctype")

        if not reference_doctype:
            return {"success": False, "error": "No reference doctype provided."}

        _meta, _guard_err = _check_doctype_allowed(reference_doctype, read_only=True)
        if _guard_err:
            return json.loads(_guard_err)

        ids = document_ids or kwargs.get("ids") or kwargs.get("documents") or []
        if not isinstance(ids, list):
            ids = [ids]

        if not ids:
            return {"success": False, "error": "No document_ids provided."}

        if not _type_read_allowed(reference_doctype, _meta) or not all(
            _readable_name(reference_doctype, doc_id) for doc_id in ids
        ):
            return _read_denied(reference_doctype)

        docs = get_documents(reference_doctype, ids)
        res_docs = [doc.as_dict() if callable(getattr(doc, "as_dict", None)) else doc for doc in docs]
        return {
            "success": True,
            "result": res_docs,
            "message": f"{len(res_docs)} {reference_doctype} document(s) fetched successfully",
        }
    except (frappe.DoesNotExistError, frappe.PermissionError, frappe.ValidationError, ValueError, KeyError) as e:
        return {"success": False, "error": str(e)}
    except Exception as e:
        # Boundary exception handler: tool contract requires returning JSON error to LLM
        logger.warning(f"handle_get_documents failed: {e!s}\n{frappe.get_traceback()}")
        return {"success": False, "error": str(e)}


def handle_create_documents(reference_doctype: str, documents: list = None, data: list = None, **kwargs):
    """
    Create multiple documents.
    Accepts either 'documents' or 'data' depending on schema auto-generation.
    """
    _meta, _guard_err = _check_doctype_allowed(reference_doctype)
    if _guard_err:
        return json.loads(_guard_err)

    docs = documents or data or []
    sanitized = [
        _sanitize_for_doctype(reference_doctype, d)
        for d in docs if isinstance(d, dict)
    ]
    return create_documents(reference_doctype, sanitized)


def handle_update_documents(reference_doctype: str, documents: list = None, data: list = None, **kwargs):
    _meta, _guard_err = _check_doctype_allowed(reference_doctype)
    if _guard_err:
        return json.loads(_guard_err)

    docs = documents or data or []
    sanitized = []
    for d in docs:
        if not isinstance(d, dict):
            continue
        d = dict(d)
        doc_id = d.get("document_id") or d.get("name")
        if not doc_id:
            continue
        fields = {k: v for k, v in d.items() if k not in ("document_id", "name")}
        fields = _sanitize_for_doctype(reference_doctype, fields)
        sanitized.append({"document_id": doc_id, **fields})
    return update_documents(reference_doctype, sanitized)


def handle_delete_documents(reference_doctype: str, document_ids: list, **kwargs):
    _meta, _guard_err = _check_doctype_allowed(reference_doctype)
    if _guard_err:
        return json.loads(_guard_err)

    return delete_documents(reference_doctype, document_ids or [])


def handle_submit_document(reference_doctype: str = None, document_id: str = None, ignore_permissions=False, **kwargs):
    try:
        if not reference_doctype:
            reference_doctype = frappe.flags.get("current_function_doctype")

        if not reference_doctype:
            return {"success": False, "error": "No reference doctype provided."}

        _meta, _guard_err = _check_doctype_allowed(reference_doctype)
        if _guard_err:
            return json.loads(_guard_err)

        if not document_id:
            document_id = kwargs.get("name")

        if not document_id:
            return {"success": False, "error": "No document ID provided."}

        if not ignore_permissions and not frappe.has_permission(reference_doctype, "submit", doc=document_id):
            return {"success": False, "error": f"No permission to submit {reference_doctype} {document_id}"}

        doc = frappe.get_doc(reference_doctype, document_id)
        doc.submit()
        commit_if_background()
        return {"success": True, "message": f"{reference_doctype} {document_id} submitted successfully"}
    except (frappe.DoesNotExistError, frappe.PermissionError, frappe.ValidationError, ValueError, KeyError) as e:
        return {"success": False, "error": str(e)}
    except Exception as e:
        logger.warning(f"handle_submit_document failed: {e!s}\n{frappe.get_traceback()}")
        return {"success": False, "error": str(e)}


def handle_cancel_document(reference_doctype: str = None, document_id: str = None, ignore_permissions=False, **kwargs):
    try:
        if not reference_doctype:
            reference_doctype = frappe.flags.get("current_function_doctype")

        if not reference_doctype:
            return {"success": False, "error": "No reference doctype provided."}

        _meta, _guard_err = _check_doctype_allowed(reference_doctype)
        if _guard_err:
            return json.loads(_guard_err)

        if not document_id:
            document_id = kwargs.get("name")

        if not document_id:
            return {"success": False, "error": "No document ID provided."}

        if not ignore_permissions and not frappe.has_permission(reference_doctype, "cancel", doc=document_id):
            return {"success": False, "error": f"No permission to cancel {reference_doctype} {document_id}"}

        doc = frappe.get_doc(reference_doctype, document_id)
        doc.cancel()
        commit_if_background()
        return {"success": True, "message": f"{reference_doctype} {document_id} cancelled successfully"}
    except (frappe.DoesNotExistError, frappe.PermissionError, frappe.ValidationError, ValueError, KeyError) as e:
        return {"success": False, "error": str(e)}
    except Exception as e:
        logger.warning(f"handle_cancel_document failed: {e!s}\n{frappe.get_traceback()}")
        return {"success": False, "error": str(e)}


def handle_get_value(doctype: str = None, filters: dict = None, fieldname=None, ignore_permissions=False, **kwargs):
    """
    Get a field value (or multiple values) from a DocType.
    Matches the auto-generated JSON schema: doctype + filters + fieldname.
    """
    if not doctype or not filters or not fieldname:
        return {
            "success": False,
            "error": "Missing required parameters: doctype, filters, fieldname"
        }

    _meta, _guard_err = _check_doctype_allowed(doctype, read_only=True)
    if _guard_err:
        return json.loads(_guard_err)

    if isinstance(filters, (list, tuple)) and not ignore_permissions:
        return {"success": False, "error": "filters must be an object of field names and values"}

    try:
        if not ignore_permissions and not _type_read_allowed(doctype, _meta):
            return _read_denied(doctype)

        if isinstance(filters, dict):
            doc_name = frappe.db.get_value(doctype, filters, "name")
        else:
            doc_name = filters

        if not ignore_permissions:
            doc_name = _readable_name(doctype, doc_name)
            if not doc_name:
                return _read_denied(doctype)
        elif not doc_name:
            return {
                "success": False,
                "error": f"No {doctype} found matching filters {filters}"
            }

        if ignore_permissions:
            result = {"success": True, "value": frappe.db.get_value(doctype, doc_name, fieldname)}
        else:
            result = _permitted_values(frappe.get_doc(doctype, doc_name), filters, fieldname)
        if not result["success"]:
            return result
        return {"doctype": doctype, "filters": filters, "fieldname": fieldname, **result}
    except Exception as e:
        logger.warning(f"handle_get_value failed: {e!s}\n{frappe.get_traceback()}")
        return {"success": False, "error": str(e)}


def handle_set_value(doctype: str = None, filters: dict = None, fieldname: str = None, value=None, ignore_permissions=False, **kwargs):
    """
    Set a field value on a document that matches filters.
    """
    if not doctype or not filters or not fieldname:
        return {"success": False, "error": "Missing required parameters"}

    if fieldname == "doctype":
        return {"success": False, "error": "The doctype of a document cannot be changed"}

    _meta, _guard_err = _check_doctype_allowed(doctype)
    if _guard_err:
        return json.loads(_guard_err)

    try:
        if isinstance(filters, dict):
            doc_name = frappe.db.get_value(doctype, filters, "name")
        else:
            doc_name = filters

        if not doc_name:
            return {
                "success": False,
                "error": f"No {doctype} found matching filters {filters}"
            }

        if not ignore_permissions and not frappe.has_permission(doctype, "write", doc=doc_name):
            return {
                "success": False,
                "error": f"You do not have write permission on {doctype} {doc_name}"
            }

        _num_vals = {fieldname: value}
        if _num_err := _numeric_field_error(doctype, _num_vals):
            return {"success": False, "error": _num_err}
        value = _num_vals[fieldname]

        doc = frappe.get_doc(doctype, doc_name)
        doc.set(fieldname, value)
        doc.save(ignore_permissions=ignore_permissions)
        commit_if_background()

        return {
            "success": True,
            "doctype": doctype,
            "name": doc_name,
            "fieldname": fieldname,
            "new_value": doc.get(fieldname)
        }

    except (frappe.DoesNotExistError, frappe.PermissionError, frappe.ValidationError, ValueError, KeyError) as e:
        return {"success": False, "error": str(e)}
    except Exception as e:
        # Boundary exception handler: tool contract requires returning JSON error to LLM
        logger.warning(f"handle_set_value failed: {e!s}\n{frappe.get_traceback()}")
        return {"success": False, "error": str(e)}


# Re-exported from crud_extras at the bottom: crud_extras imports helpers from this module,
# so this import must follow their definitions.
from huf.ai.handlers.crud_extras import (  # noqa: E402, F401
    handle_attach_file_to_document,
    handle_get_report_result,
    handle_send_email,
)
