# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""``WhatsAppGateway`` config kind: one manifest sets up a WhatsApp number.

One manifest creates or updates the Integration Settings credential and the Gateway, including business hours,
holidays and consent settings, through ``upsert.upsert_gateway``. Credentials are never inline: ``spec.credentials.
secretRef`` is a one-use ``stash://`` reference holding ``access_token``, ``app_secret`` and ``webhook_verify_token``
(plan shows ``<from stash>``; a spent reference is not asked for again). The non-secret connection details are plain
spec keys. ``catalog_id`` links the number's Meta Commerce catalog (``send_products`` refuses a number without one).
``mode: sandbox`` points the number at a Graph API stand-in and is refused unless its host is on the site's
``whatsapp_sandbox_graph_hosts`` allowlist (set once per site by the operator); ``mode: live`` (the default) uses Meta.

The write is gated by the ``system.integrations.manage`` capability (or an admin role), not by DocType permissions,
because the number's credential lives in a DocType a service role has no access to.
"""

from __future__ import annotations

import hashlib
import re
from datetime import timedelta

import frappe

from huf.ai.gateway_adapters.whatsapp_parts.sandbox_graph import is_sandbox_graph_url
from huf.ai.whatsapp.setup import credential_sync, upsert
from huf.api.v1.config import differ, ledger, schemas, secret_refs
from huf.api.v1.config.appliers.base import Applier
from huf.api.v1.config.errors import GraphHostError, SecretRefError
from huf.api.v1.config.schemas import FieldSpec, TableSpec
from huf.api.v1.errors import ValidationError

STR, INT, BOOL = FieldSpec("str"), FieldSpec("int"), FieldSpec("bool")
_TIME = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?$")
_CONNECTION = ("mode", "graph_api_url", "graph_api_version", "phone_number_id", "business_account_id", "app_id")
_REQUIRED_CONNECTION = ("phone_number_id", "business_account_id", "app_id")
_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _clock(value) -> str:
	"""``HH:MM:SS`` for a spec string or a live Time value (None for something that is not a time)."""
	if isinstance(value, timedelta):
		seconds = int(value.total_seconds())
		return f"{seconds // 3600 % 24:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"
	match = _TIME.match(str(value or "").strip())
	if not match:
		return ""
	return f"{int(match.group(1)):02d}:{match.group(2)}:{match.group(3) or '00'}"


class WhatsAppGatewayApplier(Applier):
	kind = "WhatsAppGateway"
	doctype = "Gateway"
	name_field = "gateway_name"
	scalars = {
		"is_enabled": BOOL,
		"execution_user": STR,
		"direct_policy": FieldSpec("str", ("Disabled", "Pairing", "Allow list", "Open")),
		"open_direct_ack": BOOL,
		"inbound_sender_limit": INT,
		"opt_out_keywords": STR,
		"opt_in_keywords": STR,
		"opt_out_reply_text": STR,
		"fallback_template": STR,
		"fallback_template_language": STR,
		"default_target_type": FieldSpec("str", ("Agent", "Flow")),
		"default_agent": STR,
		"default_flow": STR,
		"pin_ttl_hours": INT,
		"keyword_beats_pin": BOOL,
		"business_hours_enabled": BOOL,
		"after_hours_mode": FieldSpec("str", ("agent_24_7", "away_message", "away_template")),
		"away_message": STR,
		"away_template": STR,
		"holiday_list": STR,
		"handoff_target": FieldSpec("str", ("none", "helpdesk", "crm")),
		"handoff_message": STR,
		# the Meta Commerce catalog the number sells from (product messages need it); on a sandbox number, whatever
		# catalog id its Graph stand-in holds
		"catalog_id": STR,
	}
	tables = {
		"business_hours": TableSpec(
			"business_hours", "weekday",
			{"weekday": FieldSpec("str", _WEEKDAYS), "start_time": STR, "end_time": STR},
		),
		"holidays": TableSpec("holidays", "holiday_date", {"holiday_date": STR, "description": STR}),
	}
	hash_gated = True
	holds_inbound = True

	# --- permissions --------------------------------------------------------

	def check_permission(self, action, manifest=None, doc=None):
		"""Only integrations managers: the credential is written for them, so DocType permissions are not enough."""
		from huf.ai.whatsapp import management

		return bool(management._can_manage_integrations())

	# --- schema and validation ----------------------------------------------

	def allowed_keys(self):
		return super().allowed_keys() | set(_CONNECTION) | {"credentials"}

	def extra_schema_properties(self):
		strings = {k: {"type": "string"} for k in _CONNECTION if k != "mode"}
		return {
			**strings,
			"mode": {
				"type": "string",
				"enum": ["live", "sandbox"],
				"description": "live (default) talks to Meta. sandbox needs graph_api_url on the site's sandbox allowlist.",
			},
			"credentials": {
				"type": "object",
				"description": "stash:// reference holding access_token, app_secret and webhook_verify_token. Never inline.",
				"properties": {"secretRef": {"type": "string", "description": "stash://<credentials_ref> (one use)."}},
				"required": ["secretRef"],
				"additionalProperties": False,
			},
		}

	def validate(self, manifest):
		super().validate(manifest)
		spec, label = manifest.spec, manifest.label
		for key in _CONNECTION:
			if key in spec and not isinstance(spec[key], str):
				raise ValidationError(f"{label}: spec.{key} must be a string.")
		if spec.get("mode", "live") not in ("live", "sandbox"):
			raise ValidationError(f"{label}: spec.mode must be live or sandbox.")
		if spec.get("mode") == "sandbox" and not spec.get("graph_api_url"):
			raise ValidationError(f"{label}: spec.graph_api_url is required when mode is sandbox.")
		creds = spec.get("credentials")
		if creds is not None:
			if not isinstance(creds, dict):
				raise ValidationError(f"{label}: spec.credentials must be an object.")
			schemas.check_unknown_keys(label, "spec.credentials", creds, {"secretRef"})
			ref = secret_refs.parse(label, creds.get("secretRef"), check_site_prefix=False)
			if not ref.is_stash:
				raise ValidationError(f"{label}: spec.credentials.secretRef must be a stash://<credentials_ref> reference.")
		self._validate_tables(manifest)

	def _validate_tables(self, manifest):
		label, spec = manifest.label, manifest.spec
		for i, row in enumerate(spec.get("business_hours", [])):
			for key in ("start_time", "end_time"):
				if key in row and not _clock(row[key]):
					raise ValidationError(f"{label}: spec.business_hours[{i}].{key} must be a time such as 09:00.")
		for i, row in enumerate(spec.get("holidays", [])):
			try:
				frappe.utils.getdate(row["holiday_date"])
			except Exception:
				raise ValidationError(f"{label}: spec.holidays[{i}].holiday_date must be a date such as 2026-12-25.") from None

	def issues(self, manifest, siblings=frozenset()):
		"""``direct_policy: Open`` needs ``open_direct_ack`` and a sender limit (here or already on the gateway): plan says so
		instead of apply failing on the gateway rule."""
		spec = manifest.spec
		if spec.get("direct_policy") != "Open":
			return []
		from huf.ai.gateways.identity_policy import open_direct_problem

		stored = frappe.db.get_value("Gateway", manifest.name, ["open_direct_ack", "inbound_sender_limit"], as_dict=True) or {}
		ack = spec.get("open_direct_ack", stored.get("open_direct_ack"))
		limit = spec.get("inbound_sender_limit", stored.get("inbound_sender_limit", 20))  # the field's default is 20
		problem = open_direct_problem("WhatsApp", ack, limit)
		path = "/spec/inbound_sender_limit" if ack else "/spec/open_direct_ack"
		return [{"path": path, "code": "gateway.open_not_acknowledged", "message": f"{manifest.label}: {problem}", "severity": "error"}] if problem else []

	def references(self, manifest):
		refs = super().references(manifest)
		if manifest.spec.get("default_agent"):
			refs.append(("Agent", "Agent", manifest.spec["default_agent"]))
		return refs

	# --- secrets --------------------------------------------------------------

	def _ref(self, manifest):
		raw = (manifest.spec.get("credentials") or {}).get("secretRef")
		return secret_refs.parse(manifest.label, raw, check_site_prefix=False) if raw else None

	def secret_fingerprint(self, manifest):
		ref = self._ref(manifest)
		return hashlib.sha256(ref.raw.encode()).hexdigest()[:32] if ref else None

	def _needs_secret(self, manifest, ref) -> bool:
		"""Must this apply deliver the credential? Yes for a new number, or when the reference is new."""
		if not frappe.db.exists(self.doctype, manifest.name):
			return True
		return ledger.stored_secret(manifest.kind, manifest.name) != self.secret_fingerprint(manifest)

	def prepare(self, manifest):
		spec, label = manifest.spec, manifest.label
		if not self.check_permission("write", manifest):
			raise frappe.PermissionError  # before anything about this site (its allowlist, its stashes) is revealed
		url = spec.get("graph_api_url") or ""
		if spec.get("mode", "live") == "sandbox":
			if not is_sandbox_graph_url(url):
				raise GraphHostError(
					f"{label}: spec.graph_api_url is not on this site's sandbox allowlist "
					"(whatsapp_sandbox_graph_hosts). Ask the site operator to add the host."
				)
		elif url:
			raise ValidationError(f"{label}: spec.graph_api_url is only for mode sandbox.")
		exists = frappe.db.exists(self.doctype, manifest.name)
		if not exists:
			missing = [k for k in _REQUIRED_CONNECTION if not spec.get(k)]
			if missing:
				raise ValidationError(f"{label}: creating a number needs spec.{', spec.'.join(missing)}.")
		ref = self._ref(manifest)
		if not ref:
			if not exists:
				raise SecretRefError(f"{label}: spec.credentials.secretRef is required to create a number.", code="secret_ref_required")
			return
		if self._needs_secret(manifest, ref):
			secret_refs.check_available(label, ref, multi=True)
			held = set(secret_refs.stash_fields(label, ref))
			absent = [k for k in upsert.SECRET_KEYS if k not in held]
			if absent and not exists:
				raise SecretRefError(
					f"{label}: the stash must hold {', '.join(upsert.SECRET_KEYS)}; missing {', '.join(absent)}.",
					code="secret_ref_field_missing",
				)

	# --- diff -----------------------------------------------------------------

	def _plain(self, manifest) -> dict[str, str]:
		spec = manifest.spec
		out = {k: spec[k] for k in _CONNECTION if k != "mode" and k in spec}
		if spec.get("mode", "live") == "live" and "mode" in spec:
			out["graph_api_url"] = ""  # a number switched back to live loses its stand-in address
		return out

	def desired_tables(self, manifest):
		out = {}
		for key, rows in super().desired_tables(manifest).items():
			if key == "business_hours":
				rows = [{**r, "start_time": _clock(r.get("start_time")), "end_time": _clock(r.get("end_time"))} for r in rows]
			out[key] = rows
		return out

	def diff(self, live, manifest):
		changes = differ.diff_scalars(live, self.desired_scalars(manifest))
		for key, rows in self.desired_tables(manifest).items():
			table = self.tables[key]
			keys = sorted({k for row in rows for k in row}) or [table.key]
			have = [{k: (_clock(r.get(k)) if k.endswith("_time") else r.get(k)) for k in keys} for r in live.get(table.fieldname) or []]
			if differ.project_rows(have, keys) != differ.project_rows(rows, keys):
				changes.append({"field": key, "from": [r.get(table.key) for r in have], "to": [r[table.key] for r in rows]})
		changes += self._connection_changes(live, manifest)
		return changes

	def _connection_changes(self, live, manifest):
		settings = live.get("integration_settings")
		have = credential_sync.credentials_of(frappe.get_doc("Integration Settings", settings)) if settings else {}
		return [
			{"field": key, "from": have.get(key) or None, "to": want or None}
			for key, want in self._plain(manifest).items()
			if differ.norm(have.get(key)) != differ.norm(want)
		]

	def create_changes(self, manifest):
		changes = super().create_changes(manifest)
		changes += [{"field": k, "from": None, "to": v} for k, v in self._plain(manifest).items() if v]
		if ref := self._ref(manifest):
			changes.append({"field": "credentials.secretRef", "from": None, "to": ref.display})
		return changes

	def extra_changes(self, live, manifest, stored_hash, new_hash):
		ref = self._ref(manifest)
		if ref and self._needs_secret(manifest, ref):
			return [{"field": "credentials.secretRef", "from": None, "to": ref.display}]
		return []

	# --- writes ---------------------------------------------------------------

	def _secrets(self, manifest) -> dict | None:
		ref = self._ref(manifest)
		if ref and self._needs_secret(manifest, ref):
			return secret_refs.resolve_values(manifest.label, ref, multi=True)
		return None

	def _write(self, manifest):
		secrets = self._secrets(manifest)
		return upsert.upsert_gateway(
			manifest.name, self.desired_scalars(manifest), self.desired_tables(manifest), self._plain(manifest), secrets
		)

	def create(self, manifest):
		return self._write(manifest)

	def update(self, doc, manifest):
		return self._write(manifest)

	def delete(self, docname):
		upsert.remove_gateway(docname)


APPLIERS = (WhatsAppGatewayApplier,)
