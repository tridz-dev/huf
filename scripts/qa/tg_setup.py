"""Telegram gateway on a QA site: Integration Settings + Gateway for the test bot, webhook secret generated here.

    qa_exec.py SITE tg_setup.run '{"base_url": "https://x.trycloudflare.com", "env": "/path/telegram-test.env", "agent": "qa-prompt", "direct_policy": "Open"}'

The token is read from the env file and stored as an encrypted credential; it is never printed.
"""

import secrets

import frappe

GW = "tg-test"


def _env(path):
	out = {}
	with open(path) as fh:
		for line in fh:
			if "=" in line and not line.lstrip().startswith("#"):
				k, v = line.strip().split("=", 1)
				out[k] = v.strip().strip('"')
	return out


def run(base_url, env, agent="qa-prompt", direct_policy="Open", token=None):
	from frappe.installer import update_site_config

	update_site_config("host_name", base_url)
	token = token or _env(env)["TELEGRAM_BOT_TOKEN"]
	name = frappe.db.get_value("Integration Settings", {"display_label": "tg-test-bot"})
	doc = frappe.get_doc("Integration Settings", name) if name else frappe.new_doc("Integration Settings")
	doc.service = "telegram"
	doc.display_label = "tg-test-bot"
	doc.is_active = 1
	creds = {c.key: c for c in doc.credentials}
	for key, val in (("token", token), ("webhook_secret", secrets.token_urlsafe(24))):
		if key in creds and key != "token":
			continue
		row = creds.get(key) or doc.append("credentials", {"key": key})
		row.value = val
	doc.save(ignore_permissions=True)
	gw = frappe.get_doc("Gateway", GW) if frappe.db.exists("Gateway", GW) else frappe.new_doc("Gateway")
	gw.update(
		{
			"gateway_name": GW,
			"provider": "Telegram",
			"is_enabled": 1,
			"integration_settings": doc.name,
			"default_target_type": "Agent",
			"default_agent": agent,
			"direct_policy": direct_policy,
		}
	)
	gw.save(ignore_permissions=True)
	print("TG_GATEWAY::", gw.name, "integration", doc.name)


def call(fn, **kw):
	"""Call any dotted python function as Administrator and print its (token-redacted) JSON result."""
	import importlib
	import json
	import re

	frappe.set_user("Administrator")
	mod, name = fn.rsplit(".", 1)
	res = getattr(importlib.import_module(mod), name)(**kw)
	print("TG_CALL::", re.sub(r"\d{8,}:[A-Za-z0-9_-]{20,}", "<token>", json.dumps(res, default=str))[:3000])


def sql(query):
	import json

	print("TG_SQL::", json.dumps(frappe.db.sql(query, as_dict=True), default=str)[:6000])


def set_value(doctype, name, field, value):
	"""Save one field through the document (runs validate, like the desk would)."""
	doc = frappe.get_doc(doctype, name)
	doc.set(field, value)
	doc.save(ignore_permissions=True)
	print("TG_SET::", doctype, name, field, "=", value)
