# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""WhatsApp Flows (forms) endpoints of the fake Graph API, kept out of ``fake_graph_server`` so that file stays small.

* ``GET /{ver}/{waba}/phone_numbers``      ``{data: [{id}]}``: what credential verification reads to see that a number belongs to the account
* ``POST /{ver}/{waba}/flows``             name + categories (form data) -> ``{id}``; a DRAFT flow
* ``GET /{ver}/{waba}/flows``              ``{data: [{id, name, status, categories}], paging}``
* ``POST /{ver}/{flow}/assets``            multipart Flow JSON of a DRAFT flow -> ``{success, validation_errors}``
* ``GET /{ver}/{flow}?fields=...``         ``validation_errors`` and ``status``
* ``POST /{ver}/{flow}/publish``           refused while validation errors exist; PUBLISHED flows are immutable

The JSON check is a small stand-in for Meta's: a string ``version``, a non-empty ``screens`` list, unique upper-case
``id``s, a ``layout`` per screen that follows the rules in ``huf/ai/flowjson/rules.py`` (one Footer, a terminal
screen completes, label caps) and, when ``routing_model`` is present, targets that exist.
"""

from __future__ import annotations

import json
import re
from email import message_from_bytes
from urllib.parse import parse_qs

from huf.ai.flowjson.rules import layout_problems
from huf.testing.graph_fakes import library as fake_library

_ID_RE = re.compile(r"^[A-Za-z_]+$")


def validation_errors(flow_json) -> list[dict]:
	errors: list[dict] = []

	def err(code: str, message: str, path: str) -> None:
		errors.append({"error": code, "error_type": "FLOW_JSON_ERROR", "message": message, "line_start": 1, "pointers": [{"path": path}]})

	if not isinstance(flow_json, dict):
		return [{"error": "INVALID_FLOW_JSON", "error_type": "FLOW_JSON_ERROR", "message": "The Flow JSON must be an object.", "pointers": [{"path": ""}]}]
	if not isinstance(flow_json.get("version"), str):
		err("INVALID_PROPERTY_VALUE", "version must be a string such as 7.0", "version")
	screens = flow_json.get("screens")
	if not isinstance(screens, list) or not screens:
		err("MISSING_PROPERTY", "screens must list at least one screen", "screens")
		return errors
	seen: set[str] = set()
	for i, screen in enumerate(screens):
		sid = screen.get("id") if isinstance(screen, dict) else None
		if not isinstance(sid, str) or not _ID_RE.match(sid):
			err("INVALID_PROPERTY_VALUE", "screen id must be letters and underscores", f"screens[{i}].id")
		elif sid in seen:
			err("DUPLICATE_SCREEN_ID", f"screen id {sid} is used twice", f"screens[{i}].id")
		else:
			seen.add(sid)
		if not isinstance(screen, dict) or not isinstance(screen.get("layout"), dict):
			err("MISSING_PROPERTY", "screen needs a layout", f"screens[{i}].layout")
			continue
		for path, code, message in layout_problems(screen):  # the same rules the WhatsAppForm kind plans with
			err("INVALID_PROPERTY_VALUE", message, f"screens[{i}]." + path.replace("/", "."))
	routing = flow_json.get("routing_model")
	if isinstance(routing, dict):
		for source, targets in routing.items():
			for target in targets or []:
				if target not in seen:
					err("INVALID_ROUTING_TARGET", f"{source} routes to {target}, which is not a screen", f"routing_model.{source}")
	return errors


def _form(rec: dict) -> dict:
	return {k: v[0] for k, v in parse_qs(rec["raw"].decode("utf-8", "replace"), keep_blank_values=True).items()}


def _multipart_file(rec: dict) -> str:
	ctype = rec["headers"].get("content-type", "")
	msg = message_from_bytes(f"Content-Type: {ctype}\r\n\r\n".encode() + rec["raw"])
	for part in msg.walk():
		if part.get_filename():
			return part.get_payload(decode=True).decode("utf-8")
	return ""


def route(server, rec: dict, node: str, rest: list, method: str):
	"""``(status, payload, content_type)`` for a Flows request, or None when the request is not one.

	Also the entry point of the other fakes kept outside ``fake_graph_server`` (Meta's template library).
	"""
	if (reply := fake_library.route(server, rec, node, rest, method)) is not None:
		return reply
	if node == server.waba_id and rest == ["phone_numbers"] and method == "GET":
		return 200, {"data": [{"id": server.phone_id}], "paging": {}}, "application/json"
	if node == server.waba_id and rest == ["flows"]:
		if method == "POST":
			form = _form(rec)
			name, cats = form.get("name", ""), json.loads(form.get("categories") or "[]")
			if not re.match(r"^[a-z][a-z0-9_]{0,199}$", name) or not cats:
				return 400, {"error": {"message": "(#100) Invalid flow name or categories", "type": "OAuthException", "code": 100}}, "application/json"
			flow_id = f"7{server._next():014d}"
			server.flows[flow_id] = {"id": flow_id, "name": name, "status": "DRAFT", "categories": cats, "json": None, "validation_errors": []}
			return 200, {"id": flow_id}, "application/json"
		if method == "GET":
			rows = [{k: f[k] for k in ("id", "name", "status", "categories")} for f in server.flows.values()]
			return 200, {"data": rows, "paging": {}}, "application/json"
	flow = server.flows.get(node)
	if flow is None:
		return None
	if rest == ["assets"] and method == "POST":
		if flow["status"] == "PUBLISHED":
			return 400, {"error": {"message": "(#139001) A published flow cannot be updated", "type": "OAuthException", "code": 139001}}, "application/json"
		text = _multipart_file(rec)
		try:
			flow_json = json.loads(text)
		except ValueError:
			flow_json = None
		flow["json"], flow["validation_errors"] = flow_json, validation_errors(flow_json)
		return 200, {"success": True, "validation_errors": flow["validation_errors"]}, "application/json"
	if not rest and method == "DELETE":
		if flow["status"] == "PUBLISHED":
			return 400, {"error": {"message": "(#139001) A published flow cannot be deleted; deprecate it", "type": "OAuthException", "code": 139001}}, "application/json"
		del server.flows[flow["id"]]
		return 200, {"success": True}, "application/json"
	if rest == ["deprecate"] and method == "POST":
		if flow["status"] != "PUBLISHED":
			return 400, {"error": {"message": "(#139003) Only a published flow can be deprecated", "type": "OAuthException", "code": 139003}}, "application/json"
		flow["status"] = "DEPRECATED"
		return 200, {"success": True}, "application/json"
	if not rest and method == "GET":
		return 200, {"id": flow["id"], "status": flow["status"], "validation_errors": flow["validation_errors"]}, "application/json"
	if rest == ["publish"] and method == "POST":
		if flow["json"] is None or flow["validation_errors"]:
			return 400, {"error": {"message": "(#139002) The flow has validation errors", "type": "OAuthException", "code": 139002}}, "application/json"
		flow["status"] = "PUBLISHED"
		return 200, {"success": True}, "application/json"
	return None
