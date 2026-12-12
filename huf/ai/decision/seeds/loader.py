"""Idempotent loaders for the demo Decision Runtime rows.

Every loader checks for its key before inserting and never updates an existing
row, so `bench migrate` run twice creates nothing new. Loaders never create a
Decision Deployment or store a key, so nothing becomes callable until an admin
adds a deployment through the setup wizard.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from huf.ai.decision.seeds import load_seed_json

logger = logging.getLogger(__name__)


def _doctype_exists(doctype: str) -> bool:
	import frappe

	return bool(frappe.db.exists("DocType", doctype))


def seed_demo_policy() -> str | None:
	"""Insert the Draft demo Decision Policy when its name is absent. Returns the name or None."""
	import frappe

	from huf.ai.decision.policy import validate_policy_data

	fixture = load_seed_json("demo_policy.json")
	name = fixture["policy_name"]
	if frappe.db.exists("Decision Policy", {"policy_name": name}):
		return name
	validate_policy_data(fixture["definition"])
	from huf.ai.decision.seeds.default_model import seeded_default_model

	doc = frappe.new_doc("Decision Policy")
	doc.update({
		"policy_name": name,
		"purpose": fixture["purpose"],
		"description": fixture["description"],
		"definition_json": json.dumps(fixture["definition"], sort_keys=True),
		"schema_version": "1.0",
		"enabled": 0,
		"default_model": seeded_default_model(),
	})
	doc.insert(ignore_permissions=True)
	return name


def seed_demo_eval_set() -> str | None:
	"""Insert the demo eval set when the doctype exists (L3) and the title is absent."""
	import frappe

	if not _doctype_exists("Decision Eval Set"):
		logger.info("Decision Eval Set doctype not installed yet; demo eval set skipped")
		return None
	fixture: dict[str, Any] = load_seed_json("demo_eval_set.json")
	title = fixture["title"]
	if frappe.db.exists("Decision Eval Set", {"title": title}):
		return title
	doc = frappe.new_doc("Decision Eval Set")
	doc.update({
		"title": title,
		"policy": fixture["policy"],
		"description": fixture["description"],
		"cases": [
			{
				"tags": case["tags"],
				"weight": case["weight"],
				"state_json": json.dumps(case["state"], sort_keys=True),
				"candidates_json": json.dumps(case["candidates"]),
				"expected_json": json.dumps(case["expected"], sort_keys=True),
			}
			for case in fixture["cases"]
		],
	})
	doc.insert(ignore_permissions=True)
	return title


def seed_demo_content() -> dict[str, str | None]:
	"""Entry point for install_presets and migrate. Failures are logged, never fatal."""
	result: dict[str, str | None] = {}
	for key, loader in (("policy", seed_demo_policy), ("eval_set", seed_demo_eval_set)):
		try:
			result[key] = loader()
		except Exception:
			import frappe

			frappe.log_error(title=f"decision demo seed {key} failed", message=frappe.get_traceback())
			result[key] = None
	return result
