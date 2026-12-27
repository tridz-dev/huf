# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Meta's template library in the fake Graph API, kept out of ``fake_graph_server`` so that file stays small.

* ``GET /{ver}/message_template_library``  filters ``search, topic, usecase, industry, language, name`` -> ``{data, paging}``
* ``POST /{ver}/{waba}/message_templates`` with ``library_template_name``: UTILITY only, no ``components``, one input per
  URL or phone button, body inputs from the documented set; the template is created ``APPROVED`` (Meta's example) and
  carries ``library_template_name`` when read back.

``server.library`` (a list of entries) may be replaced by a test.
"""

from __future__ import annotations

import json

BODY_BOOLEANS = ("add_contact_number", "add_learn_more_link", "add_security_recommendation", "add_track_package_link")

DEFAULT_LIBRARY = [
	{
		"id": "1001", "name": "delivery_update_1", "language": "en_US", "category": "UTILITY", "topic": "ORDER_MANAGEMENT",
		"usecase": "SHIPMENT_CONFIRMATION", "industry": ["E_COMMERCE"], "header": "Delivery update",
		"body": "Your order {{1}} will arrive on {{2}}.", "body_params": ["A100", "2026-12-31"], "body_param_types": ["TEXT", "DATE"],
		"buttons": [{"type": "URL", "text": "Track", "url": "https://www.example.com/{{1}}"}],
	},
	{
		"id": "1002", "name": "payment_due_1", "language": "en_US", "category": "UTILITY", "topic": "PAYMENTS",
		"usecase": "PAYMENT_DUE_REMINDER", "industry": ["FINANCIAL_SERVICES"],
		"body": "Your payment of {{1}} is due on {{2}}.", "body_params": ["86.00", "2026-12-31"], "body_param_types": ["AMOUNT", "DATE"],
		"buttons": [],
	},
]


def _fail(message: str, code: int = 100):
	return 400, {"error": {"message": message, "type": "OAuthException", "code": code}}, "application/json"


def route(server, rec: dict, node: str, rest: list, method: str):
	"""``(status, payload, content_type)`` for a library request, or None when the request is not one."""
	library = server.__dict__.setdefault("library", [json.loads(json.dumps(e)) for e in DEFAULT_LIBRARY])
	if node == "message_template_library" and not rest and method == "GET":
		q = rec["query"]
		rows = [e for e in library if all(
			(not q.get(k)) or (q[k] == e.get(k) or (isinstance(e.get(k), list) and q[k] in e[k]))
			for k in ("name", "language", "topic", "usecase", "industry"))
			and (not q.get("search") or q["search"].lower() in json.dumps(e).lower())]
		return 200, {"data": rows}, "application/json"
	if not (node == server.waba_id and rest == ["message_templates"] and method == "POST"):
		return None
	body = server._json(rec)
	if "library_template_name" not in body:
		return None
	entry = next((e for e in library if e["name"] == body["library_template_name"] and e["language"] == body.get("language")), None)
	if entry is None:
		return _fail("Library template not found")
	if body.get("category") != "UTILITY" or body.get("components"):
		return _fail("Library templates must be UTILITY and carry no components")
	allowed = {"name", "language", "category", "library_template_name", "library_template_body_inputs", "library_template_button_inputs"}
	if set(body) - allowed:
		return _fail(f"Unexpected field(s) {sorted(set(body) - allowed)}")
	inputs = body.get("library_template_body_inputs") or {}
	if not isinstance(inputs, dict) or set(inputs) - set(BODY_BOOLEANS) - {"code_expiration_minutes"}:
		return _fail("Invalid library_template_body_inputs")
	needed = [b for b in entry["buttons"] if b["type"] in ("URL", "PHONE_NUMBER")]
	if len(needed) != len(body.get("library_template_button_inputs") or []):
		return _fail("give the same number of button inputs to match the library buttons")
	key = (body["name"], body["language"])
	with server.lock:
		if key in server.templates:
			return _fail("Content in this language already exists")
		tid = str(900000000000000 + server._next())
		comps = [{"type": "BODY", "text": entry["body"], "example": {"body_text": [entry["body_params"]]}}]
		if entry["buttons"]:
			comps.append({"type": "BUTTONS", "buttons": entry["buttons"]})
		server.templates[key] = {"id": tid, "name": body["name"], "language": body["language"], "category": "UTILITY",
			"status": "APPROVED", "spec": {}, "components": comps, "edit_times": [], "parameter_format": "POSITIONAL",
			"library_template_name": entry["name"]}
	return 200, {"id": tid, "status": "APPROVED", "category": "UTILITY"}, "application/json"
