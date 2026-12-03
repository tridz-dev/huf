"""Move plaintext secrets out of Knowledge Source ``advanced_config`` into the encrypted password store.

After this the column holds only the masked JSON, so list, report, export and REST reads cannot leak a secret.
Safe to re-run: rows already masked have nothing left to move.
"""

import json

import frappe
from frappe.utils.password import set_encrypted_password

from huf.ai.knowledge.api.secret_mask import join_secrets, split_config
from huf.huf.doctype.knowledge_source.advanced_secrets import DOCTYPE, FIELD, load_secrets


def _is_json_object(text) -> bool:
	try:
		return isinstance(json.loads(text), dict)
	except ValueError:
		return False


def execute():
	for row in frappe.get_all(DOCTYPE, fields=["name", "advanced_config"]):
		if not row.advanced_config or not _is_json_object(row.advanced_config):
			# Unparseable text would be blanked to "{}" by masking: leave it for a person to fix rather than lose it.
			continue
		full = join_secrets(row.advanced_config, load_secrets(row.name))
		masked, secrets = split_config(full)
		if not secrets and masked == row.advanced_config:
			continue
		if secrets:
			set_encrypted_password(DOCTYPE, row.name, json.dumps(secrets), fieldname=FIELD)
		frappe.db.set_value(DOCTYPE, row.name, "advanced_config", masked, update_modified=False)
