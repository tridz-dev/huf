"""Draft-override validation and cleaning for the Agent form draft test run."""

import json
import math

import frappe
from frappe import _

DRAFT_OVERRIDE_FIELDS = (
    "instructions", "provider", "model", "temperature", "top_p", "agent_tool",
    "agent_knowledge", "agent_mcp_server", "agent_skill",
)

# Child tables a draft can replace: fieldname -> (link field, child doctype, linked doctype, allowed row keys).
DRAFT_TABLES = {
    "agent_knowledge": ("knowledge_source", "Knowledge Source", (
        "enabled", "mode", "priority", "max_chunks", "token_budget", "min_score", "search_mode",
        "description", "rerank_enabled", "expand_parents", "auto_filter", "auto_filter_fallback")),
    "agent_mcp_server": ("mcp_server", "MCP Server", ("enabled",)),
    "agent_skill": ("skill", "Skill", ("mode", "auto_load", "priority", "description")),
}


MAX_OVERRIDE_INSTRUCTIONS = 100_000
MAX_OVERRIDE_NAME_LENGTH = 140
_RANGES = {"temperature": (0.0, 2.0), "top_p": (0.0, 1.0)}


MAX_OVERRIDE_LIST_ITEMS = 100
MAX_IGNORED_KEYS = 20
MAX_IGNORED_KEY_LENGTH = 64
MAX_INT_COLUMN = 1_000_000
MAX_SHORT_TEXT = 140
MAX_DESCRIPTION = 1000
# Row columns by kind; checked against the child doctypes' real fieldtypes (Int, Float, Check, Select, Small Text).
_INT_COLUMNS = ("priority", "max_chunks", "token_budget")
_FLAG_COLUMNS = ("enabled", "auto_load", "auto_filter", "auto_filter_fallback")
_TEXT_COLUMNS = ("mode", "search_mode", "rerank_enabled", "expand_parents")


def _check_row_value(fieldname, link_value, column, value):
    """Validate one child-table cell; the error names the table, row and column."""
    where = (fieldname, str(link_value)[:MAX_IGNORED_KEY_LENGTH], column)

    def bad(what):
        frappe.throw(_("{0}: row {1}: {2} {3}.").format(*where, what), frappe.ValidationError)

    if value is None:
        return None  # cleared input / NULL column: the caller drops it so the saved value stays
    if column in _FLAG_COLUMNS:
        if isinstance(value, bool) or value in (0, 1):
            return int(value)
        bad(_("must be 0, 1 or true/false"))
    if column in _INT_COLUMNS:
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            bad(_("must be a whole number"))
        try:
            number = float(value)
        except (ValueError, OverflowError):
            bad(_("must be a whole number"))
        if not math.isfinite(number) or number != int(number) or not 0 <= number <= MAX_INT_COLUMN:
            bad(_("must be a whole number between 0 and {0}").format(MAX_INT_COLUMN))
        return int(number)
    if column == "min_score":
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            bad(_("must be a number"))
        try:
            number = float(value)
        except (ValueError, OverflowError):
            bad(_("must be a number"))
        if not math.isfinite(number) or not 0 <= number <= 1:
            bad(_("must be between 0 and 1"))
        return number
    limit = MAX_DESCRIPTION if column == "description" else MAX_SHORT_TEXT
    if not isinstance(value, str):
        bad(_("must be text"))
    if len(value) > limit:
        bad(_("must be at most {0} characters").format(limit))
    return value


def _check_list_length(key, items):
    if len(items) > MAX_OVERRIDE_LIST_ITEMS:
        frappe.throw(
            _("{0} can have at most {1} items.").format(key, MAX_OVERRIDE_LIST_ITEMS), frappe.ValidationError
        )


def _clean_overrides(draft_overrides) -> dict:
    if isinstance(draft_overrides, str):
        try:
            draft_overrides = json.loads(draft_overrides) if draft_overrides.strip() else {}
        except ValueError:
            frappe.throw(_("draft_overrides is not valid JSON."), frappe.ValidationError)
    if not draft_overrides:
        return {}
    if not isinstance(draft_overrides, dict):
        frappe.throw(_("draft_overrides must be an object."), frappe.ValidationError)
    cleaned = {k: draft_overrides[k] for k in DRAFT_OVERRIDE_FIELDS if k in draft_overrides}
    for key in ("instructions", "provider", "model"):
        value = cleaned.get(key)
        if value is None:
            cleaned.pop(key, None)
        elif not isinstance(value, str):
            frappe.throw(_("{0} must be text.").format(key), frappe.ValidationError)
    if len(cleaned.get("instructions") or "") > MAX_OVERRIDE_INSTRUCTIONS:
        frappe.throw(
            _("instructions must be at most {0} characters.").format(MAX_OVERRIDE_INSTRUCTIONS),
            frappe.ValidationError,
        )
    for key in ("provider", "model"):
        if len(cleaned.get(key) or "") > MAX_OVERRIDE_NAME_LENGTH:
            frappe.throw(_("{0} is too long.").format(key), frappe.ValidationError)
    for key in ("temperature", "top_p"):
        if cleaned.get(key) in (None, ""):
            cleaned.pop(key, None)  # blank means "keep the saved value", like instructions/provider/model
    for key in ("temperature", "top_p"):
        if isinstance(cleaned.get(key), bool):
            frappe.throw(_("{0} must be a number.").format(key), frappe.ValidationError)
    for key in ("temperature", "top_p"):
        if key in cleaned:
            # Numeric strings such as "0.2" are accepted on purpose: the form posts values as text.
            try:
                cleaned[key] = float(cleaned[key])
            except (TypeError, ValueError, OverflowError):
                frappe.throw(_("{0} must be a number.").format(key), frappe.ValidationError)
            low, high = _RANGES[key]
            if not low <= cleaned[key] <= high:
                frappe.throw(_("{0} must be between {1} and {2}.").format(key, low, high), frappe.ValidationError)
    if "agent_tool" in cleaned:
        tools = cleaned["agent_tool"]
        if isinstance(tools, str):
            try:
                tools = json.loads(tools)
            except ValueError:
                frappe.throw(_("agent_tool must be a list of tool names."), frappe.ValidationError)
        if tools is None:
            tools = []
        if not isinstance(tools, (list, tuple)) or not all(isinstance(t, str) for t in tools):
            frappe.throw(_("agent_tool must be a list of tool names."), frappe.ValidationError)
        _check_list_length("agent_tool", tools)
        for name in tools:
            if not frappe.db.exists("Agent Tool Function", name):
                frappe.throw(_("Tool '{0}' was not found.").format(name), frappe.ValidationError)
        cleaned["agent_tool"] = list(tools)
    for fieldname, (link, _dt, keys) in DRAFT_TABLES.items():
        if fieldname in cleaned:
            cleaned[fieldname] = _clean_table_rows(fieldname, cleaned[fieldname], link, keys)
    return cleaned


def _cap_ignored(keys: list) -> tuple:
    """(first MAX_IGNORED_KEYS keys cut to MAX_IGNORED_KEY_LENGTH chars, count of the rest)."""
    return [k[:MAX_IGNORED_KEY_LENGTH] for k in keys[:MAX_IGNORED_KEYS]], max(len(keys) - MAX_IGNORED_KEYS, 0)


def _ignored_override_keys(draft_overrides) -> list:
    """Keys in the raw draft_overrides that are not editable draft fields (sorted, as text)."""
    if isinstance(draft_overrides, str):
        try:
            draft_overrides = json.loads(draft_overrides) if draft_overrides.strip() else {}
        except ValueError:
            return []
    if not isinstance(draft_overrides, dict):
        return []
    return sorted(str(k) for k in draft_overrides if k not in DRAFT_OVERRIDE_FIELDS)


def _clean_table_rows(fieldname, rows, link, keys):
    """Rows as a list of objects naming a linked record; only whitelisted columns survive."""
    if isinstance(rows, str):
        try:
            rows = json.loads(rows)
        except ValueError:
            frappe.throw(_("{0} must be a list of rows.").format(fieldname), frappe.ValidationError)
    if rows is None:
        rows = []
    if not isinstance(rows, (list, tuple)):
        frappe.throw(_("{0} must be a list of rows.").format(fieldname), frappe.ValidationError)
    _check_list_length(fieldname, rows)
    cleaned, seen = [], set()
    for row in rows:
        if isinstance(row, str):
            row = {link: row}
        if not isinstance(row, dict) or not isinstance(row.get(link), str) or not row.get(link):
            frappe.throw(_("Each {0} row needs a {1}.").format(fieldname, link), frappe.ValidationError)
        if row[link] in seen:
            frappe.throw(_("{0}: {1} is listed twice.").format(fieldname, row[link]), frappe.ValidationError)
        seen.add(row[link])
        cleaned.append({
            link: row[link],
            **{k: v for k, v in ((k, _check_row_value(fieldname, row[link], k, row[k]))
                                 for k in keys if k in row) if v is not None},
        })
    return cleaned
