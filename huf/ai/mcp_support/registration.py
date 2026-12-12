"""OAuth client registration choices for MCP discovery (no frappe state).

Preference per MCP 2025-11-25: pre-registered client > Client ID Metadata Document > Dynamic Client Registration.
Auto-obtained client ids (CIMD / DCR) are bound to the issuer that granted them; a pre-registered id is
administrator input and is never discarded automatically.
"""

CIMD_METHOD = "client_id_metadata_document"
DCR_METHOD = "dynamic_registration"
AUTO_METHODS = (CIMD_METHOD, DCR_METHOD)
CIMD_PATH = "/api/method/huf.ai.mcp_support.client_metadata.client_metadata_document"
CLIENT_NAME = "HUF"


def same_issuer(a: str | None, b: str | None) -> bool:
	return (a or "").rstrip("/") == (b or "").rstrip("/")


def issuer_changed(stored_method: str | None, stored_issuer: str | None, new_issuer: str | None) -> bool:
	"""True when an auto-registered client was bound to a different authorization server than the one now discovered."""
	return stored_method in AUTO_METHODS and bool(stored_issuer) and not same_issuer(stored_issuer, new_issuer)


def supports_cimd(as_metadata: dict) -> bool:
	return as_metadata.get("client_id_metadata_document_supported") is True


def cimd_client_id(site_origin: str) -> str:
	"""The https URL of the metadata document this site serves for itself."""
	return f"{site_origin.rstrip('/')}{CIMD_PATH}"


def client_metadata(client_id: str, redirect_uri: str) -> dict:
	return {
		"client_id": client_id,
		"client_name": CLIENT_NAME,
		"redirect_uris": [redirect_uri],
		"grant_types": ["authorization_code", "refresh_token"],
		"response_types": ["code"],
		"token_endpoint_auth_method": "none",
		"application_type": "web",
	}
