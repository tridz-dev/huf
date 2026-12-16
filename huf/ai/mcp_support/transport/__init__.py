# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Site-configured event limits for the MCP Streamable HTTP transport."""

from inspect import signature

import frappe

_CONFIG_KEY = "huf_mcp_sse_event_limits"
_DEFAULT_LIMIT = 1024 * 1024
_MAX_LIMIT = 16 * _DEFAULT_LIMIT


def streamable_http_options(server_name, streamable_http_client) -> dict[str, int]:
    limits = frappe.conf.get(_CONFIG_KEY)
    if limits is None:
        return {}
    if not isinstance(limits, dict):
        raise ValueError(f"{_CONFIG_KEY} must be a JSON object keyed by MCP Server name.")
    if server_name not in limits:
        return {}

    limit = limits[server_name]
    if type(limit) is not int or not _DEFAULT_LIMIT <= limit <= _MAX_LIMIT:
        raise ValueError(f"{_CONFIG_KEY} entries must be integers between {_DEFAULT_LIMIT} and {_MAX_LIMIT} bytes.")
    if "max_sse_event_size" not in signature(streamable_http_client).parameters:
        raise ValueError(f"{_CONFIG_KEY} requires an MCP SDK with max_sse_event_size support (2.3.0 or later).")
    return {"max_sse_event_size": limit}
