# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Retire the Decision Provider DocType (superseded by AI Provider).

Decision Deployment.provider and Decision Call.resolved_provider now link to
AI Provider. Rows written before this release may still hold Decision Provider
names in those columns (Decision Call.decision_provider was the old column).

Order of work, all before anything is deleted:

1. Map every Decision Provider row to an AI Provider (same name, key or brand).
2. Repoint Decision Deployment.provider (from its AI Model when set, else from
   the mapping) and backfill Decision Call.resolved_provider from the old
   decision_provider column.
3. Copy a stored API key to the mapped AI Provider when that one has none.
4. Write the full row (never the secret) to the Error Log.
5. Delete the DocType only if no reference is left unmapped. Otherwise the
   patch raises, so it is not recorded as done: the DocType is kept (no link is
   left dangling, nothing is lost) and the next ``bench migrate`` retries once
   the references are fixed.

The Error Log row never carries secrets: ``configuration_json`` is masked key
by key (secret-like keys and URL credentials) and ``api_base_url`` has its
userinfo and query string removed. Leftover ``__Auth`` rows for the retired
DocType hold only the encrypted ``api_key`` copied in step 3; they are deleted
together with the DocType, never earlier.

Idempotent: safe to run twice.
"""

import json
import re
from urllib.parse import urlsplit, urlunsplit

import frappe
from frappe.utils.password import get_decrypted_password, set_encrypted_password


def _slug(value) -> str:
	return re.sub(r"[^a-z0-9]", "", (value or "").lower())


def _build_mapping(rows: list[dict]) -> dict[str, str]:
	"""Decision Provider name -> AI Provider name, for rows that have a match."""
	ai_providers = frappe.get_all("AI Provider", fields=["name", "provider_brand"])
	by_slug: dict[str, str] = {}
	for provider in ai_providers:
		by_slug.setdefault(_slug(provider.name), provider.name)
		by_slug.setdefault(_slug(provider.provider_brand), provider.name)
	mapping = {}
	for row in rows:
		for candidate in (row.get("provider_name"), row.get("provider_key"), row.get("name")):
			target = by_slug.get(_slug(candidate)) if candidate else None
			if target:
				mapping[row["name"]] = target
				break
	return mapping


def _ai_provider_name(name):
	"""The stored AI Provider name for `name` (the lookup ignores case), or None."""
	return frappe.db.get_value("AI Provider", name, "name") if name else None


def _has_column(table: str, column: str) -> bool:
	return frappe.db.has_column(table, column)


def _repoint_deployments(mapping: dict[str, str]) -> list[str]:
	"""Return deployments whose provider is still not a valid AI Provider."""
	unresolved = []
	if not frappe.db.table_exists("Decision Deployment"):
		return unresolved
	for dep in frappe.get_all("Decision Deployment", fields=["name", "provider", "ai_model"]):
		target = None
		if dep.ai_model:
			target = frappe.db.get_value("AI Model", dep.ai_model, "provider")
		if not target and dep.provider:
			target = _ai_provider_name(dep.provider) or mapping.get(dep.provider)
		if target:
			if target != dep.provider:
				frappe.db.set_value("Decision Deployment", dep.name, "provider", target, update_modified=False)
		elif dep.provider:
			unresolved.append(dep.name)
	return unresolved


def _backfill_calls(mapping: dict[str, str]) -> list[str]:
	"""Fill Decision Call.resolved_provider from the legacy decision_provider column."""
	unresolved = []
	if not _has_column("Decision Call", "decision_provider"):
		return unresolved
	old_names = frappe.db.sql(
		"""select distinct decision_provider from `tabDecision Call`
		where ifnull(decision_provider, '') != '' and ifnull(resolved_provider, '') = ''""",
		pluck=True,
	)
	for old in old_names:
		target = _ai_provider_name(old) or mapping.get(old)
		if not target:
			unresolved.append(old)
			continue
		frappe.db.sql(
			"""update `tabDecision Call` set resolved_provider = %s
			where decision_provider = %s and ifnull(resolved_provider, '') = ''""",
			(target, old),
		)
	return unresolved


def _copy_keys(rows: list[dict], mapping: dict[str, str]) -> None:
	for row in rows:
		target = mapping.get(row["name"])
		if not target:
			continue
		secret = get_decrypted_password("Decision Provider", row["name"], "api_key", raise_exception=False)
		if not secret:
			continue
		existing = get_decrypted_password("AI Provider", target, "api_key", raise_exception=False)
		if not existing:
			set_encrypted_password("AI Provider", target, secret, "api_key")


_SECRET_KEY = re.compile(r"key|secret|token|password|passwd|credential|auth|bearer|signature", re.I)


def _mask_value(value):
	if isinstance(value, dict):
		return {k: ("***" if _SECRET_KEY.search(str(k)) else _mask_value(v)) for k, v in value.items()}
	if isinstance(value, list):
		return [_mask_value(v) for v in value]
	return value


def _mask_config(raw):
	"""``configuration_json`` with every secret-like key masked; unparseable text is withheld."""
	if not raw:
		return raw
	try:
		return json.dumps(_mask_value(json.loads(raw)))
	except (TypeError, ValueError):
		return "[unparseable configuration withheld]"


def _mask_url(url):
	"""``api_base_url`` without userinfo or query string (either can carry credentials)."""
	if not url:
		return url
	try:
		parts = urlsplit(url)
		host = parts.hostname or ""
		if parts.port:
			host = f"{host}:{parts.port}"
		return urlunsplit((parts.scheme, host, parts.path, "", ""))
	except ValueError:
		return "[unparseable url withheld]"


def _masked_rows(rows: list[dict]) -> list[dict]:
	return [
		{**row, "configuration_json": _mask_config(row.get("configuration_json")), "api_base_url": _mask_url(row.get("api_base_url"))}
		for row in rows
	]


def _log_rows(rows: list[dict], mapping: dict[str, str], unresolved: list[str]) -> None:
	if not rows and not unresolved:
		return
	payload = {"rows": _masked_rows(rows), "mapped_to_ai_provider": mapping, "unresolved_references": unresolved}
	frappe.log_error(
		title="Retire Decision Provider DocType",
		message=json.dumps(payload, default=str, indent=1),
	)


def execute():
	"""Repoint references, preserve data, then retire the Decision Provider DocType."""
	if not frappe.db.exists("DocType", "Decision Provider") or not frappe.db.table_exists("Decision Provider"):
		frappe.logger().info("retire_decision_provider: Decision Provider is already retired. Skipping.")
		return

	rows = frappe.get_all(
		"Decision Provider",
		fields=[
			"name",
			"provider_key",
			"provider_name",
			"adapter_id",
			"enabled",
			"is_local",
			"api_base_url",
			"timeout_seconds",
			"max_retries",
			"configuration_json",
		],
	)
	mapping = _build_mapping(rows)

	unresolved = _repoint_deployments(mapping) + _backfill_calls(mapping)
	_copy_keys(rows, mapping)
	_log_rows(rows, mapping, unresolved)

	if unresolved:
		# Raising keeps this patch out of the "done" list so a later migrate retries it.
		frappe.db.commit()  # keep the repointing and the (masked) Error Log row already written
		raise frappe.ValidationError(
			"retire_decision_provider: kept the Decision Provider DocType because these "
			f"references have no AI Provider match: {', '.join(sorted(set(map(str, unresolved))))}. "
			"Create or rename the matching AI Provider, then run bench migrate again."
		)

	frappe.delete_doc("DocType", "Decision Provider", ignore_missing=True, force=True)
	# The secret was copied to the AI Provider in step 3; drop the orphaned encrypted originals.
	frappe.db.delete("__Auth", {"doctype": "Decision Provider"})
	frappe.logger().info("retire_decision_provider: Decision Provider DocType deleted.")
