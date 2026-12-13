#!/usr/bin/env python3
# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Opt-in live WhatsApp smoke test for ONE developer-owned test number.

This is a manual tool, not CI, not a test suite, and not a product feature. It
only ever messages the number named in ``HUF_WA_SMOKE_TO``, and only when that
number is also present in ``HUF_WA_SMOKE_ALLOW``. All three guard variables are
required, even for a dry run:

    HUF_WA_SMOKE=1
    HUF_WA_SMOKE_TO=+15550001111
    HUF_WA_SMOKE_ALLOW=+15550001111

Dry run (the default) prints the plan and contacts nothing:

    cd frappe-bench
    ./env/bin/python apps/huf/tools/wa_live_smoke.py --gateway "My WhatsApp"

Actually send (per-step opt-in to Graph, through Huf's whitelisted API):

    HUF_WA_SMOKE=1 HUF_WA_SMOKE_TO=+15550001111 HUF_WA_SMOKE_ALLOW=+15550001111 \
      ./env/bin/python apps/huf/tools/wa_live_smoke.py --gateway "My WhatsApp" --live

Credentials come from env (``HUF_WA_SMOKE_TOKEN``, ``HUF_WA_SMOKE_PHONE_ID``,
``HUF_WA_SMOKE_APP_ID``, ``HUF_WA_SMOKE_APP_SECRET``, ``HUF_WA_SMOKE_WABA_ID``)
or site config (``huf_wa_smoke_token``, ``huf_wa_smoke_phone_id``, ...), falling
back to the gateway's own Integration Settings credentials. Tokens are never
printed: every emitted line is masked.

Steps: preflight (token debug, number info, webhook override read-back), then
text, template, image, audio, location and reaction sends via
``huf.ai.whatsapp_management``. Steps whose inputs are not configured are
reported as skipped, never guessed.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

SMOKE_ENV = "HUF_WA_SMOKE"
TO_ENV = "HUF_WA_SMOKE_TO"
ALLOW_ENV = "HUF_WA_SMOKE_ALLOW"
GATEWAY_ENV = "HUF_WA_SMOKE_GATEWAY"
SITE_ENV = "HUF_WA_SMOKE_SITE"

ENV_PREFIX = "HUF_WA_SMOKE_"
CONF_PREFIX = "huf_wa_smoke_"

DEFAULT_TEXT = "Huf live smoke test - safe to ignore."
DEFAULT_EMOJI = "\U0001f44d"
DEFAULT_LATITUDE = "0"
DEFAULT_LONGITUDE = "0"
GRAPH_BASE = "https://graph.facebook.com/v25.0"

SEND_STEPS = ("text", "template", "image", "audio", "location", "reaction")
ALL_STEPS = ("preflight",) + SEND_STEPS
_CONF_KEYS = {
	"token": "token",
	"phone_id": "phone_id",
	"app_id": "app_id",
	"app_secret": "app_secret",
	"waba_id": "waba_id",
	"graph_base": "graph_base",
}
_SENSITIVE_KEY_RE = re.compile(r"(token|secret|password|authorization|api[_-]?key)", re.I)
_SECRET_QUERY_RE = re.compile(r"(?i)((?:access_)?token=)[^&\s\"'<>]+")
_BEARER_RE = re.compile(r"(?i)(bearer\s+)\S+")


class SmokeRefused(Exception):
	"""A safety guard rejected the run before anything was sent."""


# --------------------------------------------------------------------- masking
def mask_secret(value: Any) -> str:
	"""A loggable placeholder for a secret; never returns the value itself."""
	text = str(value or "")
	if not text:
		return ""
	if len(text) <= 8:
		return "[masked]"
	return f"[masked:...{text[-4:]}]"


def mask_phone(value: Any) -> str:
	"""Show only the tail of a phone number so logs cannot be used as a contact list."""
	digits = _digits(value)
	if not digits:
		return ""
	if len(digits) <= 4:
		return "[masked]"
	return f"...{digits[-4:]}"


def mask_payload(value: Any, secrets: Sequence[str] = ()) -> Any:
	"""Recursively mask secret-looking keys, known secret values, and token-bearing strings."""
	if isinstance(value, Mapping):
		out: dict[str, Any] = {}
		for key, item in value.items():
			if isinstance(item, str) and item and _SENSITIVE_KEY_RE.search(str(key)):
				out[str(key)] = mask_secret(item)
			elif isinstance(item, (Mapping, list, tuple)):
				out[str(key)] = mask_payload(item, secrets)
			else:
				out[str(key)] = _mask_text(item, secrets) if isinstance(item, str) else item
		return out
	if isinstance(value, (list, tuple)):
		return [mask_payload(item, secrets) for item in value]
	if isinstance(value, str):
		return _mask_text(value, secrets)
	return value


def _mask_text(text: str, secrets: Sequence[str]) -> str:
	out = _SECRET_QUERY_RE.sub(r"\1[masked]", text)
	out = _BEARER_RE.sub(r"\1[masked]", out)
	for secret in secrets:
		if secret and len(str(secret)) >= 4:
			out = out.replace(str(secret), mask_secret(secret))
	return out


def _digits(value: Any) -> str:
	return re.sub(r"\D", "", str(value or ""))


# ----------------------------------------------------------------------- guard
def guard_error(env: Mapping[str, str]) -> str | None:
	"""Return the reason the smoke test must not run, or ``None`` when all guards pass.

	The recipient must be present in the allow list, so a typo (or a copied shell
	history) can never send to a third party.
	"""
	if str(env.get(SMOKE_ENV) or "") != "1":
		return f"refused: set {SMOKE_ENV}=1 to opt in to a live WhatsApp smoke test."
	recipient = _digits(env.get(TO_ENV))
	if not recipient:
		return f"refused: set {TO_ENV} to your own test number (digits only accepted)."
	allowed = {_digits(part) for part in str(env.get(ALLOW_ENV) or "").split(",") if _digits(part)}
	if not allowed:
		return f"refused: set {ALLOW_ENV} to the same number as {TO_ENV}."
	if recipient not in allowed:
		return (
			f"refused: recipient {mask_phone(recipient)} is not in {ALLOW_ENV}; "
			"this tool may only message your own allow-listed test number."
		)
	return None


# ------------------------------------------------------------------ configuration
@dataclass(frozen=True)
class Config:
	recipient: str
	gateway: str
	site: str
	token: str = ""
	phone_id: str = ""
	app_id: str = ""
	app_secret: str = ""
	waba_id: str = ""
	graph_base: str = GRAPH_BASE
	text: str = DEFAULT_TEXT
	template: str = ""
	template_lang: str = ""
	template_params: tuple[str, ...] = ()
	image_url: str = ""
	audio_url: str = ""
	message_id: str = ""
	emoji: str = DEFAULT_EMOJI
	latitude: str = DEFAULT_LATITUDE
	longitude: str = DEFAULT_LONGITUDE

	@property
	def secrets(self) -> tuple[str, ...]:
		return tuple(s for s in (self.token, self.app_secret) if s)

	def safe(self) -> dict[str, Any]:
		return {
			"recipient": mask_phone(self.recipient),
			"gateway": self.gateway or None,
			"site": self.site or None,
			"token": bool(self.token),
			"phone_id": mask_phone(self.phone_id) or None,
			"app_id": self.app_id or None,
			"app_secret": bool(self.app_secret),
			"waba_id": self.waba_id or None,
			"graph_base": self.graph_base,
		}


def _setting(env: Mapping[str, str], conf: Mapping[str, Any], key: str) -> str:
	env_key = ENV_PREFIX + key.upper()
	value = env.get(env_key)
	if value is None or str(value).strip() == "":
		value = conf.get(CONF_PREFIX + key)
	return str(value or "").strip()


def config_from(
	args: argparse.Namespace, env: Mapping[str, str], conf: Mapping[str, Any] | None = None
) -> Config:
	conf = conf or {}
	params = tuple(str(p) for p in (args.template_param or ()))
	return Config(
		recipient=_digits(env.get(TO_ENV)),
		gateway=str(args.gateway or env.get(GATEWAY_ENV) or "").strip(),
		site=str(args.site or env.get(SITE_ENV) or "").strip(),
		token=_setting(env, conf, "token"),
		phone_id=_setting(env, conf, "phone_id"),
		app_id=_setting(env, conf, "app_id"),
		app_secret=_setting(env, conf, "app_secret"),
		waba_id=_setting(env, conf, "waba_id"),
		graph_base=_setting(env, conf, "graph_base") or GRAPH_BASE,
		text=str(args.text or DEFAULT_TEXT),
		template=str(args.template or _setting(env, conf, "template")).strip(),
		template_lang=str(args.template_lang or _setting(env, conf, "template_lang")).strip(),
		template_params=params,
		image_url=str(args.image_url or _setting(env, conf, "image_url")).strip(),
		audio_url=str(args.audio_url or _setting(env, conf, "audio_url")).strip(),
		message_id=str(args.message_id or _setting(env, conf, "message_id")).strip(),
		emoji=str(args.emoji or DEFAULT_EMOJI),
		latitude=str(args.latitude or DEFAULT_LATITUDE),
		longitude=str(args.longitude or DEFAULT_LONGITUDE),
	)


def _merge_gateway_credentials(cfg: Config, creds: Mapping[str, Any]) -> Config:
	"""Fill blanks from a gateway's own credentials; env/site config always wins."""
	return Config(
		**{
			**cfg.__dict__,
			"token": cfg.token or str(creds.get("token") or ""),
			"phone_id": cfg.phone_id or str(creds.get("phone_id") or ""),
			"app_id": cfg.app_id or str(creds.get("app_id") or ""),
			"app_secret": cfg.app_secret or str(creds.get("app_secret") or ""),
			"waba_id": cfg.waba_id or str(creds.get("waba_id") or ""),
			"graph_base": cfg.graph_base or str(creds.get("base") or GRAPH_BASE),
		}
	)


# ------------------------------------------------------------------------ plan
@dataclass
class Step:
	name: str
	call: str = ""
	args: dict[str, Any] = field(default_factory=dict)
	skip: str = ""
	needs_message_id: bool = False

	@property
	def enabled(self) -> bool:
		return not self.skip


def build_plan(cfg: Config, steps: Sequence[str] = ALL_STEPS) -> list[Step]:
	"""The ordered plan. Nothing here performs I/O, and failed preconditions become skips."""
	wanted = set(steps)
	plan: list[Step] = []
	if "preflight" in wanted:
		plan.extend(_preflight_steps(cfg))
	if "text" in wanted:
		plan.append(
			Step("text", "send_text_message", {"gateway_name": cfg.gateway, "to": cfg.recipient, "text": cfg.text})
		)
	if "template" in wanted:
		if not cfg.template:
			plan.append(
				Step("template", skip="set HUF_WA_SMOKE_TEMPLATE (or --template) to an approved template name")
			)
		else:
			plan.append(
				Step(
					"template",
					"send_template_message",
					{
						"gateway_name": cfg.gateway,
						"to": cfg.recipient,
						"template_name": cfg.template,
						"body_params": list(cfg.template_params),
						"language_code": cfg.template_lang or None,
					},
				)
			)
	if "image" in wanted:
		if not cfg.image_url:
			plan.append(Step("image", skip="set HUF_WA_SMOKE_IMAGE_URL (or --image-url) to a public https image"))
		else:
			plan.append(
				Step(
					"image",
					"send_media_message",
					{
						"gateway_name": cfg.gateway,
						"to": cfg.recipient,
						"kind": "image",
						"link": cfg.image_url,
						"caption": "Huf live smoke image",
					},
				)
			)
	if "audio" in wanted:
		if not cfg.audio_url:
			plan.append(Step("audio", skip="set HUF_WA_SMOKE_AUDIO_URL (or --audio-url) to a public https audio file"))
		else:
			plan.append(
				Step(
					"audio",
					"send_media_message",
					{"gateway_name": cfg.gateway, "to": cfg.recipient, "kind": "audio", "link": cfg.audio_url},
				)
			)
	if "location" in wanted:
		plan.append(
			Step(
				"location",
				"send_location_message",
				{
					"gateway_name": cfg.gateway,
					"to": cfg.recipient,
					"latitude": cfg.latitude,
					"longitude": cfg.longitude,
					"name": "Huf live smoke",
				},
			)
		)
	if "reaction" in wanted:
		step = Step("reaction", "send_reaction_message", {"gateway_name": cfg.gateway, "to": cfg.recipient})
		if cfg.message_id:
			step.args["message_id"] = cfg.message_id
		else:
			step.needs_message_id = True
		step.args["emoji"] = cfg.emoji
		plan.append(step)
	return plan


def _preflight_steps(cfg: Config) -> list[Step]:
	missing = []
	if not cfg.token:
		missing.append("token")
	if not cfg.phone_id:
		missing.append("phone_id")
	if missing:
		reason = "missing " + ", ".join(missing) + " (env, site config, or gateway credentials)"
		return [Step("preflight", skip=reason)]
	steps = [
		Step(
			"preflight_token",
			"preflight_token",
			{
				"token": cfg.token,
				"phone_id": cfg.phone_id,
				"app_id": cfg.app_id,
				"app_secret": cfg.app_secret,
				"waba_id": cfg.waba_id,
				"base": cfg.graph_base,
			},
		),
		Step(
			"preflight_number",
			"preflight_number",
			{"phone_id": cfg.phone_id, "base": cfg.graph_base, "token": cfg.token},
		),
	]
	if cfg.waba_id:
		steps.append(
			Step(
				"preflight_webhook",
				"preflight_webhook",
				{"waba_id": cfg.waba_id, "base": cfg.graph_base, "token": cfg.token, "app_id": cfg.app_id},
			)
		)
	else:
		steps.append(Step("preflight_webhook", skip="set HUF_WA_SMOKE_WABA_ID to read back the webhook override"))
	return steps


# --------------------------------------------------------------------- preflight
def read_webhook_state(
	creds: Mapping[str, Any], http_get: Callable[..., Any] | None = None
) -> dict[str, Any]:
	"""Read back the WABA's subscribed apps and any per-app callback override.

	No token is included in the result. Transport failures become a structured
	``success: False`` result so the smoke report stays one JSON line per step.
	"""
	if http_get is None:
		from huf.ai.whatsapp_token_check import default_http_get

		http_get = default_http_get
	waba = str(creds.get("waba_id") or "").strip()
	base = str(creds.get("base") or GRAPH_BASE).rstrip("/")
	token = str(creds.get("token") or "")
	app_id = str(creds.get("app_id") or "").strip()
	if not waba:
		return {"success": False, "error": "no_waba_id"}
	try:
		resp = http_get(
			f"{base}/{waba}/subscribed_apps",
			headers={"Authorization": f"Bearer {token}"},
		)
		body = resp.json() if hasattr(resp, "json") else {}
	except Exception:  # noqa: BLE001 - transport detail is not useful and could leak a URL
		return {"success": False, "error": "unreachable"}
	status = int(getattr(resp, "status_code", 0) or 0)
	data = body.get("data") if isinstance(body, dict) else None
	if status >= 400 or not isinstance(data, list):
		return {"success": False, "error": "graph_error", "status": status}
	entries = [entry for entry in data if isinstance(entry, dict)]
	mine = entries
	if app_id:
		with_ids = [e for e in entries if isinstance(e.get("whatsapp_business_api_data"), dict)]
		if with_ids:
			mine = [e for e in with_ids if str(e["whatsapp_business_api_data"].get("id")) == app_id]
	fields: list[str] = []
	overrides: list[str] = []
	for entry in mine:
		for name in entry.get("subscribed_fields") or []:
			if str(name) not in fields:
				fields.append(str(name))
		override = entry.get("override_callback_uri")
		if override:
			overrides.append(str(override))
	return {
		"success": True,
		"subscribed": bool(mine),
		"app_ids": [str(e.get("whatsapp_business_api_data", {}).get("id") or "") for e in mine],
		"subscribed_fields": fields,
		"override_callback_uri": overrides,
	}


def _preflight_token(creds: Mapping[str, Any], http_get: Callable[..., Any] | None = None) -> dict[str, Any]:
	from huf.ai import whatsapp_token_check as tc

	return tc.run_check(dict(creds), http_get or tc.default_http_get)


def _preflight_number(creds: Mapping[str, Any], http_get: Callable[..., Any] | None = None) -> dict[str, Any]:
	"""Phone-number read-back on its own, so token problems do not hide number state."""
	if http_get is None:
		from huf.ai.whatsapp_token_check import default_http_get

		http_get = default_http_get
	base = str(creds.get("base") or GRAPH_BASE).rstrip("/")
	try:
		resp = http_get(
			f"{base}/{creds.get('phone_id')}",
			params={"fields": "display_phone_number,verified_name,quality_rating,messaging_limit_tier,name_status"},
			headers={"Authorization": f"Bearer {creds.get('token')}"},
		)
		body = resp.json() if hasattr(resp, "json") else {}
	except Exception:  # noqa: BLE001
		return {"success": False, "error": "unreachable"}
	status = int(getattr(resp, "status_code", 0) or 0)
	if status >= 400 or not isinstance(body, dict):
		return {"success": False, "error": "graph_error", "status": status}
	return {"success": True, "number": body}


# -------------------------------------------------------------------- execution
def dry_run_lines(plan: Sequence[Step], cfg: Config) -> list[dict[str, Any]]:
	lines = [{"step": "config", "dry_run": True, **cfg.safe()}]
	for step in plan:
		if not step.enabled:
			lines.append({"step": step.name, "dry_run": True, "skipped": step.skip})
			continue
		line = {"step": step.name, "dry_run": True, "call": step.call}
		if step.needs_message_id:
			line["message_id"] = "auto: most recent inbound message"
		line["args"] = _public_args(step.args)
		lines.append(line)
	return lines


def _public_args(args: Mapping[str, Any]) -> dict[str, Any]:
	"""Plan args without token/secret values (they are never part of a step payload anyway)."""
	return {key: value for key, value in args.items() if key not in ("token", "app_secret")}


def execute(
	plan: Sequence[Step],
	api: Mapping[str, Callable[..., Any]],
	cfg: Config,
	emit: Callable[[dict[str, Any]], None],
) -> int:
	"""Run the plan through ``api`` in order; each step yields one masked JSON line."""
	secrets = cfg.secrets
	failures = 0
	for step in plan:
		if not step.enabled:
			emit(mask_payload({"step": step.name, "skipped": True, "reason": step.skip}, secrets))
			continue
		args = dict(step.args)
		if step.needs_message_id:
			message_id, reason = _latest_inbound(api, cfg)
			if not message_id:
				emit(mask_payload({"step": step.name, "skipped": True, "reason": reason}, secrets))
				continue
			args["message_id"] = message_id
		try:
			result = api[step.call](**args)
		except Exception as exc:  # noqa: BLE001 - local API failures must not abort the remaining steps
			failures += 1
			emit(mask_payload({"step": step.name, "ok": False, "error": type(exc).__name__}, secrets))
			continue
		ok = result.get("success") is not False if isinstance(result, dict) else True
		line = {"step": step.name, "ok": bool(ok), "result": result}
		if step.needs_message_id:
			line["reaction_to"] = str(args.get("message_id") or "")[:32]
		emit(mask_payload(line, secrets))
		if not ok:
			failures += 1
	return 1 if failures else 0


def _latest_inbound(api: Mapping[str, Callable[..., Any]], cfg: Config) -> tuple[str, str]:
	lister = api.get("list_messages")
	if not lister:
		return "", "no message_id given and list_messages is unavailable"
	try:
		result = lister(gateway_name=cfg.gateway, phone=cfg.recipient, limit=10)
	except Exception as exc:  # noqa: BLE001
		return "", f"could not list messages ({type(exc).__name__})"
	for item in (result or {}).get("items") or []:
		if isinstance(item, dict) and item.get("direction") == "in" and item.get("message_id"):
			return str(item["message_id"]), ""
	return "", "no inbound message from this number; set HUF_WA_SMOKE_MESSAGE_ID"


# ------------------------------------------------------------------------ wiring
def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
	parser = argparse.ArgumentParser(
		description="Opt-in live WhatsApp smoke test. Dry run unless --live is given.",
		formatter_class=argparse.RawDescriptionHelpFormatter,
	)
	parser.add_argument("--site", default=None, help="Frappe site (default: HUF_WA_SMOKE_SITE)")
	parser.add_argument("--gateway", default=None, help="WhatsApp Gateway name (default: HUF_WA_SMOKE_GATEWAY)")
	parser.add_argument(
		"--live", action="store_true", help="actually contact Meta and send (requires all guards)"
	)
	parser.add_argument("--dry-run", action="store_true", help="print the plan only (default)")
	parser.add_argument("--steps", default=",".join(ALL_STEPS), help="comma-separated subset of steps")
	parser.add_argument("--text", default=DEFAULT_TEXT)
	parser.add_argument("--template", default="")
	parser.add_argument("--template-lang", default="")
	parser.add_argument("--template-param", action="append", default=[], help="repeatable body parameter")
	parser.add_argument("--image-url", default="")
	parser.add_argument("--audio-url", default="")
	parser.add_argument(
		"--message-id", default="", help="inbound message id to react to (auto-detected when empty)"
	)
	parser.add_argument("--emoji", default=DEFAULT_EMOJI)
	parser.add_argument("--latitude", default=DEFAULT_LATITUDE)
	parser.add_argument("--longitude", default=DEFAULT_LONGITUDE)
	args = parser.parse_args(argv)
	steps = tuple(s.strip() for s in str(args.steps).split(",") if s.strip())
	unknown = [s for s in steps if s not in ALL_STEPS]
	if unknown:
		parser.error("unknown step(s): " + ", ".join(unknown))
	args.steps = steps or ALL_STEPS
	return args


def _emit_json(payload: dict[str, Any]) -> None:
	print(json.dumps(payload, sort_keys=True, default=str))


def _emit_error(payload: dict[str, Any]) -> None:
	print(json.dumps(payload, sort_keys=True, default=str), file=sys.stderr)


def _connect(site: str) -> Any:
	import frappe

	if not site:
		raise SmokeRefused("refused: pass --site or set HUF_WA_SMOKE_SITE.")
	frappe.init(site=site)
	frappe.connect()
	frappe.set_user("Administrator")
	return frappe


def _live_api() -> dict[str, Callable[..., Any]]:
	from huf.ai import whatsapp_management as mgmt

	return {
		"send_text_message": mgmt.send_text_message,
		"send_template_message": mgmt.send_template_message,
		"send_media_message": mgmt.send_media_message,
		"send_location_message": mgmt.send_location_message,
		"send_reaction_message": mgmt.send_reaction_message,
		"list_messages": mgmt.list_messages,
	}


def _resolve_gateway(cfg: Config) -> Config:
	if not cfg.gateway:
		return cfg
	from huf.ai import whatsapp_token_check as tc

	try:
		creds = tc.resolve_credentials(cfg.gateway)
	except Exception:  # noqa: BLE001 - missing/invalid gateway config is reported, not raised
		return cfg
	return _merge_gateway_credentials(cfg, creds)


def main(
	argv: Sequence[str] | None = None,
	env: Mapping[str, str] | None = None,
	api: Mapping[str, Callable[..., Any]] | None = None,
	http_get: Callable[..., Any] | None = None,
	out: Callable[[dict[str, Any]], None] | None = None,
	err: Callable[[dict[str, Any]], None] | None = None,
	conf: Mapping[str, Any] | None = None,
) -> int:
	"""Entry point. ``api``/``http_get`` are injection seams for the guard tests."""
	env = dict(os.environ if env is None else env)
	emit = out or _emit_json
	emit_err = err or _emit_error
	args = _parse_args(argv)
	refusal = guard_error(env)
	if refusal:
		emit_err({"step": "guard", "ok": False, "error": "refused", "reason": refusal})
		return 2
	live = bool(args.live) and not bool(args.dry_run)
	cfg = config_from(args, env, conf)
	if live and not cfg.gateway:
		emit_err(
			{
				"step": "guard",
				"ok": False,
				"error": "refused",
				"reason": "refused: --gateway (or HUF_WA_SMOKE_GATEWAY) is required to send.",
			}
		)
		return 2

	frappe_module = None
	release = False
	try:
		if live and api is None:
			try:
				frappe_module = _connect(cfg.site)
			except SmokeRefused as exc:
				emit_err({"step": "guard", "ok": False, "error": "refused", "reason": str(exc)})
				return 2
			release = True
			cfg = config_from(args, env, dict(frappe_module.conf or {}))
			cfg = _resolve_gateway(cfg)
			api = _live_api()
		if not live:
			for line in dry_run_lines(build_plan(cfg, args.steps), cfg):
				emit(mask_payload(line, cfg.secrets))
			return 0

		if api is None:
			emit_err({"step": "guard", "ok": False, "error": "refused", "reason": "no API available"})
			return 2
		plan = build_plan(cfg, args.steps)
		funcs = {
			"preflight_token": lambda **kw: _preflight_token(kw, http_get),
			"preflight_number": lambda **kw: _preflight_number(kw, http_get),
			"preflight_webhook": lambda **kw: read_webhook_state(kw, http_get),
			**api,
		}
		return execute(plan, funcs, cfg, emit)
	finally:
		if release and frappe_module is not None:
			frappe_module.destroy()


if __name__ == "__main__":
	raise SystemExit(main())
