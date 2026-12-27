"""Saved plans: `plan` returns a `plan_id`, `apply {plan_id}` applies exactly what was reviewed.

The id is a hash of the manifests, the options, the bundle's current revision and what each resource looked
like when it was planned (its action, diff and last-modified time). The request itself is kept in the cache
for an hour, scoped to the user who planned. Applying a plan plans again first; if the new id differs, live
state moved and the apply stops with `409 plan_stale`. Nothing here writes to the database.
"""

from __future__ import annotations

import hashlib
import json

import frappe

from huf.api.v1.config import schemas
from huf.api.v1.config.errors import PlanNotFoundError
from huf.api.v1.config.options import PlanOptions

TTL_SECONDS = 60 * 60
PREFIX = "pl_"


def fingerprint(manifests, opts: PlanOptions, revision: int, items: list[dict]) -> str:
	state = [
		[i["kind"], i["name"], i["action"], i.get("hash"), i.get("live_modified"), i.get("changes")]
		for i in items
	]
	payload = {
		"manifests": sorted((m.to_raw() for m in manifests), key=lambda r: (r["kind"], r["metadata"]["name"])),
		# same plan with or without full_check; takeover counts only when sent (older plan ids stay valid)
		"options": {k: v for k, v in opts.to_dict().items() if k != "full_check" and (k != "takeover" or v)},
		"revision": revision,
		"state": state,
	}
	digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode())
	return PREFIX + digest.hexdigest()[:32]


def _key(plan_id: str, user: str) -> str:
	return f"huf_cfg_plan:{user}:{plan_id}"


def save(plan_id: str, manifests, opts: PlanOptions) -> None:
	frappe.cache.set_value(
		_key(plan_id, frappe.session.user),
		{"manifests": [m.to_raw() for m in sorted(manifests, key=lambda m: m.index)], "options": opts.to_dict()},
		expires_in_sec=TTL_SECONDS,
	)


def load(plan_id) -> tuple[list, PlanOptions]:
	if not isinstance(plan_id, str) or not plan_id.startswith(PREFIX):
		raise PlanNotFoundError()
	stored = frappe.cache.get_value(_key(plan_id, frappe.session.user))
	if not stored:
		raise PlanNotFoundError()
	manifests = [schemas.parse_manifest(raw, i) for i, raw in enumerate(stored["manifests"])]
	known = PlanOptions.__dataclass_fields__
	return manifests, PlanOptions(**{k: v for k, v in stored["options"].items() if k in known})
