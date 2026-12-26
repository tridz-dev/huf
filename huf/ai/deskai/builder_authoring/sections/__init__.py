"""Section library. ``REGISTRY`` maps a section kind to its module.

A section module has ``KIND``, ``VARIANTS`` (the first one is the default), ``SLOTS`` for the guide,
``validate(raw, ctx) -> dict`` and ``compile(sec, ctx) -> dict`` returning exactly one section block.
"""

from .commerce import contact_facts, faq, form_link, pricing, stats
from .data import collection, facts, record_body, record_header
from .frame import cta, footer, hero, nav, not_found, page_header
from .product import comparison, integrations, logo_strip, product_ui, service_list
from .story import features, media, quotes, rich_text, showcase, statement, steps, team, timeline

_MODULES = (
	nav, footer, hero, page_header, statement, features, showcase, steps, stats, quotes, collection,
	record_header, record_body, facts, pricing, faq, team, timeline, contact_facts, form_link, rich_text,
	cta, media, not_found, product_ui, logo_strip, service_list, comparison, integrations,
)  # fmt: skip
REGISTRY = {module.KIND: module for module in _MODULES}


def describe() -> dict[str, dict]:
	"""Kinds, variants and slots for the authoring catalog."""
	return {
		kind: {"about": module.ABOUT, "variants": list(module.VARIANTS), "slots": dict(module.SLOTS)}
		for kind, module in REGISTRY.items()
	}
