# Copyright (c) 2025, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from huf.ai.provider_security import validate_api_base_url


class AIProvider(Document):
	def validate(self):
		self.validate_provider_name()
		self.validate_api_key()
		self.validate_api_base_url()
		self.validate_pricing_agreement()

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
		# (<provider>/<model>), so it must be a single word.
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
		from huf.ai.cost_calculator.discounts import invalidate_provider_discount

		invalidate_provider_discount(self.name)
		# get_model_price_meta caches each model's provider brand.
		try:
			frappe.cache().delete_keys("huf_model_price_meta:")
		except Exception:
			pass

	def validate_api_key(self):
		if self.is_local_llm:
			if not (self.api_base_url or self.url):
				frappe.throw(_("API Base URL or URL is required for a local LLM provider."))
			if not self.api_key:
				# Local providers (Ollama, LM Studio) need no key; set a dummy
				# value to satisfy legacy readers that expect one.
				self.api_key = "not-needed"
		elif not self.api_key:
			frappe.throw(_("API Key is required for cloud providers."))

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
