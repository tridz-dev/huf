"""Adapter seam between Huf's remote-site policy and one remote flavour (version + transport).

v1 ships a single adapter, ``frappe_v16_mcp``, that delegates to the existing ``policy``, ``probe`` and
``prevalidate`` code. Callers go through ``get_adapter(site.adapter)``; an unknown name raises
``UnknownAdapter`` so a site never silently falls back to v16 behaviour (fail closed).
"""

from huf.ai.remote_site import policy, prevalidate, probe

DEFAULT_ADAPTER = "frappe_v16_mcp"


class UnknownAdapter(Exception):
	"""The site names an adapter that is not registered."""


class RemoteAdapter:
	"""Operations the managed remote-site code needs from a remote. Subclass and register to add a flavour."""

	name = ""

	def probe(self, client, extra_doctypes=()):
		"""Who-am-I plus permissions lookup -> ``{remote_user, remote_roles, tier, escalation_capable, reasons}``."""
		raise NotImplementedError

	def server_config(self, site, credential):
		"""Transport config for the derived MCP Server row (dict of MCP Server field values, no name/links)."""
		raise NotImplementedError

	def is_write_tool(self, tool_name, read_only_hint=None):
		"""Read-only tool classification."""
		raise NotImplementedError

	def parse_schema_fields(self, result):
		"""Field list from a schema-fetch result (prevalidation), or None."""
		raise NotImplementedError

	def schema_tool(self):
		"""``(tool_name, arguments_builder)`` used to fetch a doctype schema."""
		raise NotImplementedError

	def count_tool(self):
		"""``(tool_name, arguments_builder)`` for a count/exists check; builder takes (doctype, name)."""
		raise NotImplementedError

	def parse_count(self, result):
		raise NotImplementedError

	def run_report_tool_def(self):
		raise NotImplementedError

	def map_error(self, text):
		"""Map a remote error text to ``{error_code, ...}`` or None."""
		raise NotImplementedError

	def doctype_scope(self, tool_name, arguments, allowed_doctypes):
		"""Scope check on the doctype a call touches; returns an error message or None."""
		raise NotImplementedError

	def remote_version(self, probe_result):
		"""Remote version string if the probe reports one, else None."""
		return (probe_result or {}).get("remote_version")


class FrappeV16McpAdapter(RemoteAdapter):
	"""Frappe v16 over its built-in MCP endpoint. Thin delegation; the logic stays in policy/probe/prevalidate."""

	name = DEFAULT_ADAPTER

	def probe(self, client, extra_doctypes=()):
		return probe.probe_credential(client, extra_doctypes)

	def server_config(self, site, credential):
		return {
			"transport_type": "http",
			"server_url": policy.mcp_url(site.site_url),
			"auth_type": "custom_header",
			"auth_header_name": "Authorization",
			"auth_header_value": f"token {credential.get_password('api_key')}:{credential.get_password('api_secret')}",
		}

	def is_write_tool(self, tool_name, read_only_hint=None):
		return policy.is_write_tool(tool_name, read_only_hint)

	def parse_schema_fields(self, result):
		return prevalidate.parse_schema_fields(result)

	def schema_tool(self):
		return "get_doctype_schema", lambda doctype: {"doctype": doctype}

	def count_tool(self):
		return "count_documents", lambda doctype, name: {"doctype": doctype, "filters": {"name": name}}

	def parse_count(self, result):
		return prevalidate._count(result)

	def run_report_tool_def(self):
		return policy.run_report_tool_def()

	def map_error(self, text):
		return policy.map_remote_error(text)

	def doctype_scope(self, tool_name, arguments, allowed_doctypes):
		return policy.check_doctype_scope(tool_name, arguments, allowed_doctypes)


_REGISTRY = {}


def register(adapter):
	_REGISTRY[adapter.name] = adapter
	return adapter


def get_adapter(name=None):
	"""Adapter for ``name`` (empty means the default). Unknown names raise ``UnknownAdapter``."""
	key = name or DEFAULT_ADAPTER
	try:
		return _REGISTRY[key]
	except KeyError:
		raise UnknownAdapter(f"Unknown remote site adapter: {key}") from None


def adapter_names():
	return sorted(_REGISTRY)


register(FrappeV16McpAdapter())
