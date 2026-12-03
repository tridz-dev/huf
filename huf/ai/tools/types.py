from huf.ai.tools.registry import PermissionAwareToolRegistry

# Guest-allowed tools of these types MUST pin a reference_doctype; otherwise the
# LLM could supply an arbitrary doctype and, combined with the guest
# ignore_permissions bypass, reach data outside the tool's intended scope.
_GUEST_DOCTYPE_PINNED_TYPES = {
    "Get Document",
    "Get Multiple Documents",
    "Get List",
    "Create Document",
    "Create Multiple Documents",
    "Update Document",
    "Update Multiple Documents",
    "Delete Document",
    "Delete Multiple Documents",
    "Attach File to Document",
    "Submit Document",
    "Cancel Document",
    "Get Amended Document",
    "Get Value",
    "Set Value",
}

# Guest-allowed tools of these types MUST pin a reference_report; otherwise the
# LLM could supply an arbitrary report and read data outside the tool's intended scope.
_GUEST_REPORT_PINNED_TYPES = {
    "Get Report Result",
}

MUTATING_TOOL_TYPES = PermissionAwareToolRegistry.MUTATING_TOOL_TYPES


# OpenAPI-import risk kinds (see huf/ai/openapi_import/classify.py) mapped onto Agent Tool Function safety fields.
# Unknown kinds fall back to the write policy, which is the conservative default.
OPENAPI_DESTRUCTIVE_DEFAULT_ROLES = "System Manager"


def openapi_safety_fields(kind: str, *, loosened_roles: str | None = None) -> dict:
	"""Map a classifier kind to tool-safety fields. ``loosened_roles`` is an import-time admin override for destructive ops."""
	if kind == "read":
		return {"is_read_only": 1, "requires_confirmation": 0}
	if kind == "destructive":
		roles = loosened_roles or OPENAPI_DESTRUCTIVE_DEFAULT_ROLES
		return {"is_read_only": 0, "requires_confirmation": 1, "required_roles": roles}
	return {"is_read_only": 0, "requires_confirmation": 1}
