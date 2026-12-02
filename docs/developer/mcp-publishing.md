# MCP servers and publishing

Huf tracks MCP servers as `MCP Server` records. Read them through the API:

```bash
curl -s -H "X-Huf-Api-Key: $HUF_API_KEY" \
  "https://my.site/huf/api/v1/mcp-servers?limit=20"
curl -s -H "X-Huf-Api-Key: $HUF_API_KEY" https://my.site/huf/api/v1/mcp-servers/<mcp_server_id>
```

Both routes need the `mcp:read` scope; list filters include `enabled` and `transport_type`.

## Publishing guidance

- Register a server in Desk (MCP Server), then attach it to agents as tools; the API exposes it read-only.
- Treat server credentials as secrets: they are never returned by the API.
- Keep tool names stable. Renaming a tool breaks agents that reference it; add a new tool and deprecate the old one.
- Verify with `GET /huf/api/v1/tools` that the server's tools appear for the key you will use in production.

See [api-v1](api-v1.md) for the versioning rules that apply to the API itself.
