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
		# get_model_price_meta caches each model's provider brand.
		try:
			frappe.cache().delete_keys("huf_model_price_meta:")
		except Exception:
			pass

	def validate_api_key(self):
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
