"""OpenAPI import core (pure Python, no Frappe imports, no network)."""

from huf.ai.openapi_import.normalize import OperationSpec, normalize_spec, parse_openapi
from huf.ai.openapi_import.parser import OpenAPIImportError, load_spec

__all__ = ["OpenAPIImportError", "OperationSpec", "load_spec", "normalize_spec", "parse_openapi"]
