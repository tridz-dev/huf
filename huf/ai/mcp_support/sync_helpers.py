# Copyright (c) 2025, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Synchronous helpers for read-only knowledge backends (split out of mcp_client)."""

import asyncio
import json
from typing import Any


class MCPToolError(RuntimeError):
    """An MCP tool call failed or returned an error result (message is safe to show)."""


def extract_tool_payload(result: Any) -> Any:
    """Turn an ``execute_mcp_tool`` result into plain data.

    Prefers ``structuredContent``; otherwise parses the joined text parts as JSON and falls
    back to the raw text. Any error marker (``error``, ``success: False``, ``isError``) raises
    ``MCPToolError`` so callers never map an error payload into results.
    """
    if not isinstance(result, dict):
        raise MCPToolError("MCP tool returned an unexpected result")
    if result.get("error") or result.get("success") is False or result.get("isError"):
        raise MCPToolError(str(result.get("error") or "MCP tool reported an error")[:300])
    structured = result.get("structuredContent")
    if structured is not None:
        return structured
    parts = result.get("content") or []
    texts = [
        str(part.get("text", ""))
        for part in parts
        if isinstance(part, dict) and part.get("type") == "text"
    ]
    text = "\n".join(texts).strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def call_mcp_tool_sync(
    server_name: str,
    tool_name: str,
    arguments: dict,
    timeout_seconds: float = 30.0,
) -> Any:
    """Run ``execute_mcp_tool`` from synchronous code with a hard timeout.

    Uses the same permission check, approval gate and session handling as agent tools.
    When an event loop is already running in this thread, the call runs in a helper thread,
    which has no Frappe request context: the permission check then fails closed.
    Raises ``asyncio.TimeoutError`` when the call does not finish in time.
    """

    from huf.ai import mcp_client  # late lookup: tests patch ``mcp_client.execute_mcp_tool``

    async def bounded():
        return await asyncio.wait_for(
            mcp_client.execute_mcp_tool(server_name=server_name, tool_name=tool_name, arguments=arguments),
            timeout_seconds,
        )

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(bounded())
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, bounded()).result()
