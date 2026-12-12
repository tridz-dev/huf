"""Remove stale app-provided tool records after a full discovery pass."""

import frappe


def remove_orphaned_tools(valid_tool_names, failed_tool_declarations, logger):
	errors = []
	try:
		existing_tools = frappe.get_all(
			"Agent Tool Function",
			filters={"types": "App Provided"},
			fields=["name", "tool_name", "function_path", "provider_app"],
		)
		for tool in existing_tools:
			declaration = (tool.provider_app, tool.tool_name, tool.function_path)
			if tool.tool_name in valid_tool_names or declaration in failed_tool_declarations:
				continue

			try:
				frappe.delete_doc("Agent Tool Function", tool.name, ignore_permissions=True, force=True)
			except Exception as error:
				message = f"Failed to delete orphaned tool '{tool.tool_name}': {error!s}"
				errors.append(message)
				logger.warning(message)
	except Exception as error:
		message = f"Failed to cleanup orphaned tools: {error!s}"
		errors.append(message)
		logger.warning(message)
	return errors
