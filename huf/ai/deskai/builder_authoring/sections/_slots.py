"""Declarative slots: one definition gives a section its validation and its line in the authoring guide."""

from __future__ import annotations

import difflib
import re
from collections.abc import Callable
from typing import Any, NamedTuple

JINJA = ("{{", "{%", "{#", ".__")
_TAG = re.compile(r"</?[a-zA-Z][^<>]*>")
# no backslash: browsers read it as a slash, so /\\host would leave the site
_CHAR = r"""[^\s\\"'<>`]"""
_SAFE_HREF = re.compile(
	rf"/(?!/){_CHAR}*|#[\w-]+|https?://(?!/){_CHAR}+|mailto:[^\s@\\\"'<>`]+@[^\s@\\\"'<>`]+|tel:\+?[\d\s().-]+"
)
_SAFE_SRC = re.compile(rf"/(?!/){_CHAR}+|https://{_CHAR}+")
_ID = re.compile(r"[a-z][a-z0-9-]{0,39}")
TONES = ("paper", "surface", "ink", "accent")


class Field(NamedTuple):
	parse: Callable[[Any, str, Callable], Any]
	spec: str
	required: bool = False


def near(value: Any, options) -> str | None:
	match = difflib.get_close_matches(str(value), [str(o) for o in options], n=1, cutoff=0.6)
	return f"Did you mean '{match[0]}'?" if match else None


def clean_text(value: Any, path: str, error: Callable, limit: int = 400, *, multiline: bool = False) -> str:
	"""Plain copy that is safe to put in a Builder page."""
	if isinstance(value, int | float) and not isinstance(value, bool):
		value = str(value)
	if not isinstance(value, str) or not value.strip():
		error(path, "bad_text", "must be non-empty text.")
		return ""
	text = value.strip() if multiline else re.sub(r"\s+", " ", value).strip()
	if any(marker in text for marker in JINJA):
		error(path, "template_syntax", "contains template syntax ({{, {%, {# or .__), which breaks the page.")
	if _TAG.search(text):
		error(path, "html_in_text", "contains HTML; slots take plain text.", fix="Remove the tags.")
	if len(text) > limit:
		error(path, "too_long", f"is {len(text)} characters; the limit is {limit}.", fix="Shorten it.")
	return text


def safe_href(value: Any) -> bool:
	return isinstance(value, str) and bool(_SAFE_HREF.fullmatch(value)) and not any(m in value for m in JINJA)


def clean_href(value: Any, path: str, error: Callable) -> str:
	if isinstance(value, str) and safe_href(value.strip()):
		return value.strip()
	error(
		path,
		"bad_link",
		f"'{value}' is not a usable link.",
		fix="Use a site path (/contact), a section anchor (#pricing), https://, mailto: or tel:.",
	)
	return "/"


def text(limit: int = 160, *, required: bool = False, about: str = "text", multiline: bool = False) -> Field:
	def parse(value, path, error):
		return clean_text(value, path, error, limit, multiline=multiline)

	return Field(parse, f"{about}, up to {limit} characters", required)


def choice(options: tuple[str, ...], about: str = "") -> Field:
	def parse(value, path, error):
		if value in options:
			return value
		error(
			path, "bad_choice", f"'{value}' is not allowed.", fix=near(value, options), allowed=list(options)
		)
		return options[0]

	return Field(parse, f"{' | '.join(options)}{f' ({about})' if about else ''}")


def flag(about: str) -> Field:
	def parse(value, path, error):
		if not isinstance(value, bool):
			error(path, "bad_type", "must be true or false.")
		return bool(value)

	return Field(parse, f"true or false: {about}")


def number(low: int, high: int, about: str) -> Field:
	def parse(value, path, error):
		if type(value) is int and low <= value <= high:
			return value
		error(path, "out_of_range", f"must be a whole number from {low} to {high}.")
		return low

	return Field(parse, f"{low} to {high}: {about}")


COUNT = {"count_label": text(60, about="noun after the live number of records, like 'courses open now'")}


def check_count(sec: dict, ctx) -> None:
	if sec.get("count_label") and (ctx.source or {}).get("mode", "detail") == "detail":
		ctx.error(f"{ctx.path}.count_label", "needs_source", "count_label needs a source that lists records.")


def href(*, required: bool = False) -> Field:
	return Field(clean_href, "link: /path, #section-id, https://, mailto: or tel:", required)


def group(fields: dict[str, Field], *, required: bool = False, about: str = "") -> Field:
	def parse(value, path, error):
		return check_fields(value, fields, path, error)

	return Field(parse, f"{about}{describe_inline(fields)}", required)


def many(fields: dict[str, Field] | Field, low: int, high: int, *, required: bool = True) -> Field:
	inner = group(fields) if isinstance(fields, dict) else fields

	def parse(value, path, error):
		if not isinstance(value, list):
			error(path, "bad_type", "must be a list.")
			return []
		if not low <= len(value) <= high:
			error(path, "bad_count", f"has {len(value)} entries; it takes {low} to {high}.")
		return [inner.parse(entry, f"{path}[{i}]", error) for i, entry in enumerate(value[:high])]

	return Field(parse, f"list of {low}-{high}: {inner.spec}", required)


def link(*, required: bool = False) -> Field:
	return group({"label": text(40, required=True), "href": href(required=True)}, required=required)


def links(high: int, *, low: int = 1, required: bool = False) -> Field:
	return many({"label": text(40, required=True), "href": href(required=True)}, low, high, required=required)


def image(*, required: bool = False) -> Field:
	def parse_src(value, path, error):
		if (
			isinstance(value, str)
			and _SAFE_SRC.fullmatch(value.strip())
			and not any(m in value for m in JINJA)
		):
			return value.strip()
		error(
			path,
			"bad_image",
			f"'{value}' is not an image address.",
			fix="Use /files/name.jpg or an https:// URL.",
		)
		return ""

	src = Field(parse_src, "/files/... or https://", True)
	return group(
		{"src": src, "alt": text(160, required=True, about="what the picture shows")}, required=required
	)


def describe_inline(fields: dict[str, Field]) -> str:
	return "{" + "; ".join(f"{k}{'' if f.required else '?'}: {f.spec}" for k, f in fields.items()) + "}"


def describe(fields: dict[str, Field]) -> dict[str, str]:
	"""The public SLOTS of a section."""
	return {k: f"{'required. ' if f.required else ''}{f.spec}" for k, f in fields.items()}


def check_fields(raw: Any, fields: dict[str, Field], path: str, error: Callable) -> dict:
	if not isinstance(raw, dict):
		error(path, "bad_type", f"must be an object with {', '.join(fields)}.")
		return {}
	out = {}
	for key in raw:
		if key not in fields:
			error(
				f"{path}.{key}",
				"unknown_slot",
				f"'{key}' is not a slot here.",
				fix=near(key, fields),
				allowed=list(fields),
			)
	for key, field in fields.items():
		if raw.get(key) is None:
			if field.required:
				error(f"{path}.{key}", "missing_slot", f"needs '{key}': {field.spec}.")
			continue
		out[key] = field.parse(raw[key], f"{path}.{key}", error)
	return out


def check_section(raw: dict, ctx, kind: str, variants: tuple[str, ...], fields: dict[str, Field]) -> dict:
	"""Shared part of every section's ``validate``: id, variant, tone and the declared slots."""
	path = ctx.path
	slots = {k: v for k, v in raw.items() if k not in ("kind", "id", "variant", "tone")}
	out = {
		"kind": kind,
		"id": raw.get("id") or kind.replace("_", "-"),
		"variant": raw.get("variant") or variants[0],
	}
	if not isinstance(out["id"], str) or not _ID.fullmatch(out["id"]):
		ctx.error(
			f"{path}.id", "bad_id", "id takes lower case letters, digits and hyphens, starting with a letter."
		)
		out["id"] = kind.replace("_", "-")
	if out["variant"] not in variants:
		wrong = out["variant"]
		ctx.error(
			f"{path}.variant", "unknown_variant", f"{kind} has no variant '{wrong}'.",
			fix=near(wrong, variants), allowed=list(variants),
		)  # fmt: skip
		out["variant"] = variants[0]
	if raw.get("tone") is not None:
		out["tone"] = choice(TONES).parse(raw["tone"], f"{path}.tone", ctx.error)
	out.update(check_fields(slots, fields, path, ctx.error))
	return out
