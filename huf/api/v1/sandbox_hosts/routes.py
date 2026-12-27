"""Sandbox Graph host allowlist routes, appended to `registry.ROUTES`."""

HOSTS_REQUEST = {
	"type": "object",
	"required": ["host"],
	"properties": {"host": {"type": "string", "description": "A host name or IP address with an optional port, for example `emulator.internal:8660`."}},
}

HOSTS_RESPONSE = {
	"type": "object",
	"properties": {
		"hosts": {
			"type": "array",
			"items": {
				"type": "object",
				"properties": {
					"host": {"type": "string"},
					"managed": {"type": "boolean", "description": "True when the entry is in the site's own list (this API can remove it); false when the server configuration sets it."},
				},
			},
		}
	},
}


def build_sandbox_host_routes(Route, _ep, _ep_no_params) -> tuple:
	common = {"scope": "gateways:sandbox", "tags": ("gateways",), "response_schema": HOSTS_RESPONSE}
	return (
		Route(
			"GET", "/sandbox/graph-hosts", "listSandboxGraphHosts",
			"System Manager only: the Graph API hosts a sandbox gateway may point at",
			"huf.api.v1.sandbox_hosts.handlers:handle_list", **common,
		),
		Route(
			"POST", "/sandbox/graph-hosts", "addSandboxGraphHost",
			"System Manager only: allow one more sandbox Graph API host (takes effect at once, no restart)",
			"huf.api.v1.sandbox_hosts.handlers:handle_add", request_schema=HOSTS_REQUEST, **common,
		),
		Route(
			"POST", "/sandbox/graph-hosts/remove", "removeSandboxGraphHost",
			"System Manager only: stop allowing a sandbox Graph API host",
			"huf.api.v1.sandbox_hosts.handlers:handle_remove", request_schema=HOSTS_REQUEST, **common,
		),
	)
