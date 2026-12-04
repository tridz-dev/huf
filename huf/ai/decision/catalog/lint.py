"""Catalog lint: every entry resolves to a registered adapter and transport."""

from __future__ import annotations

from huf.ai.decision.catalog import CatalogEntry, list_catalog
from huf.ai.decision.catalog.entry import VALID_NEEDS


def lint_catalog(entries: list[CatalogEntry] | None = None, *, backends=None, transports=None) -> list[str]:
	"""Return a list of error strings (empty when the catalog is consistent)."""
	from huf.ai.decision.registry import discover_backends
	from huf.ai.decision.transports.registry import discover_transports

	entries = list_catalog() if entries is None else entries
	backends = discover_backends() if backends is None else backends
	transports = discover_transports() if transports is None else transports
	errors: list[str] = []
	seen: set[str] = set()
	for entry in entries:
		if entry.key in seen:
			errors.append(f"{entry.key}: duplicate key")
		seen.add(entry.key)
		if entry.adapter_id not in backends:
			errors.append(f"{entry.key}: adapter {entry.adapter_id!r} is not registered")
		if entry.wire_protocol not in transports:
			errors.append(f"{entry.key}: transport {entry.wire_protocol!r} is not registered")
		if entry.wire_protocol != "litellm_sdk" and not entry.endpoint_path.startswith("/"):
			errors.append(f"{entry.key}: endpoint_path must start with '/'")
		if not set(entry.needs) <= VALID_NEEDS:
			errors.append(f"{entry.key}: invalid needs")
		if "bedrock" in f"{entry.vendor} {entry.key}".lower():
			errors.append(f"{entry.key}: Bedrock is not a Decisions provider")
	return errors
