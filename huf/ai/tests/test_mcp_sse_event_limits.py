# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Exercise the real MCP Streamable HTTP parser through HUF's session opener."""

import inspect
import json
import pathlib
import sys
import unittest
from contextlib import AsyncExitStack
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "testing"))
import _stub_env  # noqa: E402

_stub_env.install()

from huf.ai import mcp_client  # noqa: E402
from huf.ai.mcp_support.transport import streamable_http_options  # noqa: E402

try:
    from mcp.client.streamable_http import streamable_http_client
except ImportError:
    streamable_http_client = None


_MIB = 1024 * 1024
_HAS_SIZE_OPTION = (
    streamable_http_client is not None
    and "max_sse_event_size" in inspect.signature(streamable_http_client).parameters
)


class TestStreamableHttpOptions(unittest.TestCase):
    def test_rejects_invalid_sizes(self):
        for limit in (None, True, 0, _MIB - 1, 16 * _MIB + 1, "2097152", 2.5):
            with (
                self.subTest(limit=limit),
                patch.object(mcp_client.frappe, "conf", {"huf_mcp_sse_event_limits": {"Catalog": limit}}),
                self.assertRaisesRegex(ValueError, "must be integers between"),
            ):
                streamable_http_options("Catalog", None)

    def test_rejects_invalid_site_config(self):
        with (
            patch.object(mcp_client.frappe, "conf", {"huf_mcp_sse_event_limits": 2 * _MIB}),
            self.assertRaisesRegex(ValueError, "must be a JSON object"),
        ):
            streamable_http_options("Catalog", None)

    def test_older_sdk_keeps_default_and_rejects_explicit_override(self):
        def older_client(url, *, http_client):
            pass

        with patch.object(mcp_client.frappe, "conf", {"huf_mcp_sse_event_limits": {"Catalog": 2 * _MIB}}):
            self.assertEqual(streamable_http_options("Other Server", older_client), {})
            with self.assertRaisesRegex(ValueError, "MCP SDK .*2.3.0"):
                streamable_http_options("Catalog", older_client)


@unittest.skipUnless(streamable_http_client, "Requires the MCP SDK")
class TestMcpSseEventLimits(unittest.IsolatedAsyncioTestCase):
    async def test_unconfigured_server_accepts_small_event(self):
        result = await self.list_tools({}, 100)
        self.assertEqual([tool.name for tool in result.tools], ["large_tool"])

    @unittest.skipUnless(_HAS_SIZE_OPTION, "Requires the MCP SDK Streamable HTTP size option")
    async def test_unconfigured_server_accepts_an_event_larger_than_one_mib(self):
        for limits in (None, {"Other Server": 4 * _MIB}):
            with self.subTest(limits=limits):
                result = await self.list_tools(limits, _MIB)
                self.assertEqual([tool.name for tool in result.tools], ["large_tool"])

    @unittest.skipUnless(_HAS_SIZE_OPTION, "Requires the MCP SDK Streamable HTTP size option")
    async def test_unconfigured_server_rejects_events_over_two_mib(self):
        with self.assertRaises(Exception) as error:
            await self.list_tools(None, 2 * _MIB)
        self.assertIn(
            "Server-sent event exceeded the 2097152 byte limit",
            mcp_client._format_mcp_error(error.exception),
        )

    @unittest.skipUnless(_HAS_SIZE_OPTION, "Requires the MCP SDK Streamable HTTP size option")
    async def test_server_override_accepts_an_event_above_the_default(self):
        result = await self.list_tools({"Catalog": 3 * _MIB}, 2 * _MIB)
        self.assertEqual([tool.name for tool in result.tools], ["large_tool"])

    @unittest.skipUnless(_HAS_SIZE_OPTION, "Requires the MCP SDK Streamable HTTP size option")
    async def test_server_override_can_keep_the_one_mib_limit(self):
        with self.assertRaises(Exception) as error:
            await self.list_tools({"Catalog": _MIB}, _MIB)
        self.assertIn(
            "Server-sent event exceeded the 1048576 byte limit",
            mcp_client._format_mcp_error(error.exception),
        )

    async def list_tools(self, limits, description_size):
        http = mcp_client._mcp_http_module()

        def respond(request):
            self.assertEqual(request.headers["Authorization"], "Bearer fake-token")
            message = json.loads(request.content)
            if message["method"] == "initialize":
                return http.Response(200, json={
                    "jsonrpc": "2.0",
                    "id": message["id"],
                    "result": {
                        "protocolVersion": message["params"]["protocolVersion"],
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "fake", "version": "1"},
                    },
                })
            if message["method"] == "notifications/initialized":
                return http.Response(202)

            self.assertEqual(message["method"], "tools/list")
            data = json.dumps({
                "jsonrpc": "2.0",
                "id": message["id"],
                "result": {"tools": [{
                    "name": "large_tool",
                    "description": "x" * description_size,
                    "inputSchema": {"type": "object"},
                }]},
            })
            return http.Response(
                200, content=f"event: message\ndata: {data}\n\n".encode(),
                headers={"Content-Type": "text/event-stream"},
            )

        server = SimpleNamespace(
            name="Catalog", server_url="https://example.com/mcp", transport_type="http", timeout_seconds=5,
        )
        headers = {"Authorization": "Bearer fake-token"}
        conf = {} if limits is None else {"huf_mcp_sse_event_limits": limits}
        client = http.AsyncClient(headers=headers, transport=http.MockTransport(respond))
        with (
            patch.object(mcp_client.frappe, "conf", conf),
            patch.object(mcp_client.managed_calls, "http_client", return_value=client) as http_client,
        ):
            async with AsyncExitStack() as stack:
                session = await mcp_client._open_mcp_session(server, headers, stack)
                http_client.assert_called_once_with(server, server.server_url, http, headers, 5.0)
                return await session.list_tools()


if __name__ == "__main__":
    unittest.main()
