"""Catalog entry type and validation (contract 2.3)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from typing import Any, Literal

VALID_NEEDS = frozenset({"api_key", "base_url", "model_id"})
_KEY = re.compile(r"^[a-z0-9_.-]+/[A-Za-z0-9_.:-]+$")
_CAPS = ("supports_select", "supports_judge", "supports_score", "supports_parallel_questions", "supports_probabilities", "supports_confidence")


@dataclass(frozen=True)
class CatalogEntry:
	key: str
	label: str
	vendor: str
	family: str
	adapter_id: str
	wire_protocol: str
	default_base_url: str | None
	endpoint_path: str
	provider_model_id: str
	capabilities: dict[str, bool]
	pricing: dict | None
	docs_url: str | None
	needs: list[str]
	source: Literal["builtin", "hook", "seed"]
	#: "verified" (listed in the LiteLLM decisions provider table), "documented" (Huf has run it)
	#: or "unverified" (template; the user must confirm).
	verification: str = "unverified"
	#: provider/model string LiteLLM uses, for proxy and SDK users.
	litellm_model: str | None = None
	notes: str | None = None
	enabled: bool = True


_ENTRY_FIELDS = {f.name for f in fields(CatalogEntry)}


def entry_from_dict(data: Mapping[str, Any], *, source: str) -> CatalogEntry:
	"""Build and validate an entry from a plain dict. Raises ``ValueError`` when invalid."""
	if not isinstance(data, Mapping):
		raise ValueError("catalog entry must be an object")
	values = {k: v for k, v in data.items() if k in _ENTRY_FIELDS and k != "source"}
	key = values.get("key")
	if not isinstance(key, str) or not _KEY.match(key):
		raise ValueError(f"invalid catalog key: {key!r}")
	for required in ("label", "vendor", "family", "adapter_id", "wire_protocol", "provider_model_id"):
		if not isinstance(values.get(required), str):
			raise ValueError(f"{key}: {required} is required")
	if not values["wire_protocol"]:
		raise ValueError(f"{key}: wire_protocol is empty")
	values.setdefault("default_base_url", None)
	values.setdefault("endpoint_path", "")
	values.setdefault("pricing", None)
	values.setdefault("docs_url", None)
	needs = list(values.get("needs") or [])
	if not set(needs) <= VALID_NEEDS:
		raise ValueError(f"{key}: invalid needs {needs}")
	values["needs"] = needs
	caps = dict(values.get("capabilities") or {})
	if not all(isinstance(v, bool) for v in caps.values()):
		raise ValueError(f"{key}: capabilities must be booleans")
	values["capabilities"] = {name: bool(caps.get(name, False)) for name in _CAPS}
	if source not in ("builtin", "hook", "seed"):
		raise ValueError(f"invalid source {source!r}")
	return CatalogEntry(source=source, **values)
