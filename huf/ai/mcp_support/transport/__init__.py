# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Event limits for the MCP Streamable HTTP transport."""

from inspect import signature

import frappe

_CONFIG_KEY = "huf_mcp_sse_event_limits"
_MIB = 1024 * 1024
_MIN_LIMIT = _MIB
_DEFAULT_LIMIT = 5 * _MIB
_MAX_LIMIT = 16 * _MIB


def streamable_http_options(server_name, streamable_http_client) -> dict[str, int]:
    limits = frappe.conf.get(_CONFIG_KEY)
    if limits is None:
        limits = {}
    if not isinstance(limits, dict):
        raise ValueError(f"{_CONFIG_KEY} must be a JSON object keyed by MCP Server name.")

    limit = limits.get(server_name, _DEFAULT_LIMIT)
    if type(limit) is not int or not _MIN_LIMIT <= limit <= _MAX_LIMIT:
        raise ValueError(f"{_CONFIG_KEY} entries must be integers between {_MIN_LIMIT} and {_MAX_LIMIT} bytes.")
    if "max_sse_event_size" not in signature(streamable_http_client).parameters:
        if server_name not in limits:
            return {}
        raise ValueError(f"{_CONFIG_KEY} requires an MCP SDK with max_sse_event_size support (2.3.0 or later).")
    return {"max_sse_event_size": limit}
