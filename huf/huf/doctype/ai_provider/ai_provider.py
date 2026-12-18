# Copyright (c) 2025, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

import json

import frappe
from frappe import _
from frappe.model.document import Document
from huf.ai.provider_security import validate_api_base_url


_CREDENTIAL_HEADER_MARKERS = ("auth", "key", "token", "secret", "cookie", "password", "credential")


def _is_credential_header(name) -> bool:
	"""True for header names that would carry a credential (kept out of this plain-text field)."""
	lowered = str(name).lower()
	return any(marker in lowered for marker in _CREDENTIAL_HEADER_MARKERS)


class AIProvider(Document):
	def validate(self):
		self.validate_provider_name()
		self.validate_api_key()
		self.validate_api_base_url()
		self.validate_extra_headers()
		self.validate_pricing_agreement()
		self.validate_price_source()

	def validate_price_source(self):
		from huf.ai.cost_calculator.price_source import PROVIDER_CHOICES, PROVIDER_INHERIT

		source = self.get("price_source") or PROVIDER_INHERIT
		if source not in PROVIDER_CHOICES:
			frappe.throw(_("Price source must be one of: {0}.").format(", ".join(PROVIDER_CHOICES)))
		self.price_source = source

	def validate_pricing_agreement(self):
		if self.discount_type == "Percent":
			pct = self.discount_percent or 0
			if not 0 <= pct <= 100:
				frappe.throw(_("Discount % must be between 0 and 100."))
		for row in self.get("discounts") or []:
			if row.discount_type == "Percent" and not 0 <= (row.percent or 0) <= 100:
				frappe.throw(_("Row {0}: Discount % must be between 0 and 100.").format(row.idx))
			if row.discount_type == "Negotiated rates" and not any(
				(row.get(f) or 0) > 0
				for f in ("input_per_1m", "output_per_1m", "cached_input_per_1m", "cache_write_per_1m")
			):
				frappe.throw(_("Row {0}: enter at least one negotiated rate.").format(row.idx))
			if row.valid_from and row.valid_to and row.valid_from > row.valid_to:
				frappe.throw(_("Row {0}: Valid From is after Valid To.").format(row.idx))
		if self.valid_from and self.valid_to and self.valid_from > self.valid_to:
			frappe.throw(_("Valid From is after Valid To."))

	def validate_provider_name(self):
		# The provider name becomes the LiteLLM model routing prefix
		# (<provider>/<model>), so it must be a single word. HUF Inference is
		# exempt: its model ids are sent whole (see providers/litellm.py).
		if self.provider_brand == "huf-inference":
			return
		if self.provider_name and any(c.isspace() for c in self.provider_name):
			if self.is_new():
				frappe.throw(_("Provider name becomes the model routing prefix — use a single word, e.g. 'Ollama'."))
			else:
				# Existing records keep working via explicit model prefixes;
				# only warn so edits are not blocked.
				frappe.msgprint(
					_("Provider names with spaces cannot be used as a model routing prefix. Use model names with an explicit prefix (e.g. 'ollama_chat/gpt-oss:20b')."),
					indicator="orange",
				)

	def on_update(self):
		self._invalidate_price_caches()

	def on_trash(self):
		self._invalidate_price_caches()

	def _invalidate_price_caches(self):
		# Models cache their provider, brand, resolved price source and discounts.
		from huf.ai.cost_calculator.discounts import invalidate_provider_discount
		from huf.ai.cost_calculator.lookup import invalidate_price_caches_after_commit

		invalidate_provider_discount(self.name)
		invalidate_price_caches_after_commit()

	def validate_api_key(self):
		if self.provider_brand == "huf-inference":
			# Disconnect clears the key but keeps the row and its synced models.
			return
		if self.provider_mode == "Subscription CLI":
			# Subscription CLI providers are driven entirely by the linked
			# Subscription Runtime (a local/SSH/Docker CLI session) — they
			# never hold a cloud API key.
			if not self.subscription_runtime:
				frappe.throw(_("Subscription Runtime is required when Provider Mode is Subscription CLI."))
			if not self.api_key:
				# Set a dummy value to satisfy legacy readers that expect one.
				self.api_key = "not-needed"
			return
		if self.is_local_llm:
			if not (self.api_base_url or self.url):
				frappe.throw(_("API Base URL or URL is required for a local LLM provider."))
			if not self.api_key:
				# Local providers (Ollama, LM Studio) need no key; set a dummy
				# value to satisfy legacy readers that expect one.
				self.api_key = "not-needed"
		elif not self.api_key:
			frappe.throw(_("API Key is required for cloud providers."))

	def validate_extra_headers(self):
		raw = (self.extra_headers or "").strip()
		if not raw:
			return
		try:
			data = json.loads(raw)
		except ValueError:
			frappe.throw(_("Extra Headers must be a JSON object, e.g. {\"x-session\": \"huf\"}."))
		if not isinstance(data, dict) or not all(isinstance(v, (str, int, float)) for v in data.values()):
			frappe.throw(_("Extra Headers must be a JSON object of header names to simple values."))
		if any(_is_credential_header(k) for k in data):
			frappe.throw(_("Put the key in the API Key field, not in Extra Headers."))

	def validate_api_base_url(self):
		validate_api_base_url(self.api_base_url)

@frappe.whitelist()
def get_provider_settings(provider_name):
    """
    Finds Single DocTypes that match the pattern '{Provider} % Settings'
    """
    if not provider_name:
        return []

    candidates = frappe.db.sql("""
        SELECT name FROM `tabDocType`
        WHERE issingle = 1
        AND name LIKE %s
        AND name LIKE '%%Settings'
    """, (f"%{provider_name}%",), as_dict=True)

    return [c.name for c in candidates]


@frappe.whitelist()
def get_configured_providers():
    """Return providers that have an API key configured (or are local LLMs).

    Only names and brands are returned; keys are never exposed.
    """
    providers = frappe.get_all(
        "AI Provider",
        fields=["name", "provider_brand", "is_local_llm"],
    )
    result = []
    for p in providers:
        if p.is_local_llm:
            result.append({"name": p.name, "provider_brand": p.provider_brand})
            continue
        try:
            key = frappe.get_doc("AI Provider", p.name).get_password("api_key")
        except Exception:
            key = None
            frappe.log_error(
                message=f"Failed to read API key for AI Provider '{p.name}':\n\n{frappe.get_traceback()}",
                title="AI Provider Key Read Error",
            )
        if key:
            result.append({"name": p.name, "provider_brand": p.provider_brand})
    return result


@frappe.whitelist()
def get_price_source_context(provider: str) -> dict:
	"""Price source of one provider plus counts of its models (no model names)."""
	frappe.has_permission("AI Provider", "read", provider, throw=True)
	from huf.ai.cost_calculator import price_source as ps

	setting = frappe.db.get_value("AI Provider", provider, "price_source") or ps.PROVIDER_INHERIT
	global_default = ps.get_global_setting()
	# Counts only, so no per-model read check is needed beyond the provider read above.
	rows = frappe.db.sql(
		"SELECT price_source, use_custom_pricing, COUNT(name) AS n FROM `tabAI Model`"
		" WHERE provider = %s GROUP BY price_source, use_custom_pricing",
		(provider,),
		as_dict=True,
	)
	counts = {"inherit": 0, "override": 0, "custom": 0}
	by_source: dict[str, int] = {}
	for row in rows:
		n = int(row.get("n") or 0)
		info = ps.resolve_from_settings(
			row.get("price_source"), setting, global_default, custom=bool(row.get("use_custom_pricing"))
		)
		if info["effective"] == ps.CUSTOM:
			counts["custom"] += n
		elif info["level"] == "model":
			counts["override"] += n
		else:
			counts["inherit"] += n
		by_source[info["effective"]] = by_source.get(info["effective"], 0) + n
	return {
		"provider": provider,
		"setting": setting,
		"global_default": global_default,
		"is_override": setting in ps.GLOBAL_CHOICES,
		**counts,
		"by_source": by_source,
	}
