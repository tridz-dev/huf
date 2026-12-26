"""Shape of a Builder page spec and the pure rules for text, links and routes. No database here."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from huf.ai.deskai.builder_authoring.brief import contract
from huf.ai.deskai.builder_authoring.data.source import route_variables

ARCHETYPES = ("landing", "listing", "detail", "about", "pricing", "contact", "article", "simple")
SPEC_KEYS = ("route", "title", "archetype", "meta", "brief", "design", "content", "source", "sections")
META_KEYS = ("description", "image", "language", "noindex")

MAX_TITLE, MAX_ROUTE, MAX_DESCRIPTION, MAX_TEXT = 140, 140, 320, 20_000
MAX_SECTIONS, MAX_DEPTH, MAX_SPEC_BYTES = 24, 12, 64_000

JINJA = re.compile(r"\{\{|\{%|\{#|\}\}|%\}|#\}|\.__")
HTML = re.compile(r"<\s*[A-Za-z/!?]")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u202a-\u202e\u2066-\u2069]")
BAD_SCHEME = re.compile(r"^[\s\x00-\x20]*(javascript|vbscript|data|file|blob)\s*:", re.I)
URL_KEYS = frozenset({"url", "href", "link", "src", "image", "logo", "photo", "avatar", "video", "poster", "map"})
ADDRESS = re.compile(r"^\s*(?:[/\\#]|[\w+.&-]*\s*[:;])")
LINK_IN_TEXT = re.compile(r"(?=\]\(([^)\s]*))")  # overlapping, so one link cannot hide another
SECTION_ID = re.compile(r"^[a-z][a-z0-9-]{0,39}$")

STATIC_PART = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
VARIABLE_PART = re.compile(r"^(:[A-Za-z][A-Za-z0-9_]*|<[A-Za-z][A-Za-z0-9_]*>)$")
RESERVED_FIRST = frozenset(
	{
		"api", "app", "apps", "assets", "backups", "builder", "desk", "files", "huf", "login", "logout", "me", "method",
		"private", "printview", "socket.io", "studio", "dev", "update-password", "website_script", "list", "message",
		"404", "robots", "sitemap", "rss", "search", "signup", "setup-wizard", "third_party_apps", "qrcode",
	}
)  # fmt: skip
RESERVED_VARIABLES = frozenset({"cmd", "data", "doctype", "name", "page", "route", "_lang", "sid"})


def text_problem(value: str) -> tuple[str, str] | None:
	"""(code, message) when a text could run or break something in the rendered page."""
	if JINJA.search(value):
		return "template_code", "Text cannot contain template markers such as {{, {%, {# or '.__'."
	if HTML.search(value):
		return "html", "Text cannot contain HTML. Write plain text; sections add the markup."
	if CONTROL.search(value):
		return "control_characters", "Text contains invisible control characters."
	if len(value) > MAX_TEXT:
		return "too_long", f"Text is longer than {MAX_TEXT} characters."
	return None


def url_problem(value: Any, *, image: bool = False) -> tuple[str, str] | None:
	"""Site paths, https and (for links) http, #anchors, mailto and tel."""
	if not isinstance(value, str) or not value.strip():
		return "missing", "An address is required."
	if text_problem(value) or re.search(r"[\s\"'<>\\`]", value) or value.startswith("//"):
		return "unsafe_url", f"{value[:80]!r} is not a safe address."
	schemes = ("https://", "/") if image else ("https://", "http://", "/", "#", "mailto:", "tel:")
	if not value.startswith(schemes):
		return "unsafe_url", f"{value[:80]!r} must start with one of: {', '.join(schemes)}"
	if image and value.startswith("/private/"):
		return "private_file", "A private file is not visible to visitors. Use a public file."
	return None


def scan_text(value: Any, path: str, ctx: Any, *, key: str = "", depth: int = 0) -> None:
	"""Refuse unsafe text anywhere in a spec, whatever the section modules check on their own."""
	if depth > MAX_DEPTH:
		ctx.error(path, "too_deep", "This value is nested too deeply.")
	elif isinstance(value, str):
		name = key.rsplit("_", 1)[-1]
		problem = text_problem(value)
		if not problem and name in URL_KEYS and ADDRESS.match(value):
			problem = url_problem(value)
		if not problem and name == "body":  # long text may hold [label](address)
			problem = next((bad for link in LINK_IN_TEXT.findall(value) if (bad := url_problem(link))), None)
		if problem:
			ctx.refuse_text(path, *problem)
	elif isinstance(value, Mapping):
		for name, item in value.items():
			if not isinstance(name, str) or text_problem(name):
				ctx.error(path, "bad_key", "Keys must be plain words.")
				continue
			scan_text(item, f"{path}.{name}" if path else name, ctx, key=name, depth=depth + 1)
	elif isinstance(value, list | tuple):
		for i, item in enumerate(value):
			scan_text(item, f"{path}[{i}]", ctx, key=key, depth=depth + 1)


def clean_text(value: Any, path: str, ctx: Any, *, most: int, required: bool = False) -> str:
	"""One line of plain text for a title or description. '<' and '>' are refused: the page head does not escape."""
	if value is None or (isinstance(value, str) and not value.strip()):
		if required:
			ctx.error(path, "missing", f"{path} is required.")
		return ""
	if not isinstance(value, str):
		ctx.error(path, "wrong_type", f"{path} must be text.")
		return ""
	text = " ".join(value.split())
	if len(text) > most:
		ctx.error(path, "too_long", f"{path} is {len(text)} characters; the most is {most}.")
	if "<" in text or ">" in text:
		ctx.error(path, "html", f"{path} cannot contain < or >.")
	return text


def check_route(value: Any, ctx: Any, path: str = "route", *, variables: int = 0) -> str | None:
	"""A normalized route, or None with the reason in ctx. ``variables`` is how many :name parts it must have."""
	if not isinstance(value, str) or not value.strip(" /"):
		ctx.error(path, "missing", "A route is required.", 'Example: "courses" or "courses/:course".')
		return None
	route = value.strip().strip("/")
	parts, before = route.split("/"), ctx.attempts
	if len(route) > MAX_ROUTE:
		ctx.error(path, "too_long", f"The route is longer than {MAX_ROUTE} characters.")
	for i, part in enumerate(parts):
		if VARIABLE_PART.match(part):
			if i == 0:
				ctx.error(path, "root_catch_all", "The first part cannot be a variable: it would take over the site.")
		elif not STATIC_PART.fullmatch(part):
			better = re.sub(r"[^a-z0-9_-]+", "-", part.lower()).strip("-_")
			fix = f"Use {better!r}." if better and better != part else None
			ctx.error(path, "bad_route", f"{part!r} is not a valid route part: use a-z, 0-9, '-' and '_'.", fix)
	if parts[0].lower() in RESERVED_FIRST:
		ctx.error(path, "reserved_route", f"/{parts[0]} belongs to the system.", "Choose another first part.")
	names = route_variables(route)
	if len(names) != variables:
		need = "exactly one variable, like courses/:course" if variables else "no variable; only a detail page has one"
		ctx.error(path, "route_variable", f"This route needs {need}.")
	for name in names:
		if name.lower() in RESERVED_VARIABLES:
			ctx.error(path, "reserved_variable", f"The variable {name!r} is used by the system.", "Use 'record_id'.")
	return route if ctx.attempts == before else None


def route_pattern(route: str) -> tuple[str, ...]:
	"""Route with every variable reduced to '*': two dynamic routes with the same pattern collide."""
	return tuple("*" if VARIABLE_PART.match(part) else part for part in route.strip("/").split("/"))


def spec_schema() -> dict[str, Any]:
	"""Short human description of the spec; section slots come from the registry through service.catalog()."""
	return {
		"route": "a-z 0-9 - _ and /; a detail page ends in one variable, like courses/:course",
		"title": f"page title, up to {MAX_TITLE} characters",
		"archetype": list(ARCHETYPES),
		"meta": {
			"description": f"search and share text, up to {MAX_DESCRIPTION} characters",
			"image": "share image URL",
			"language": "like en or ar",
			"noindex": "true to keep it out of search engines",
		},
		"brief": contract.schema_text(),
		"content": "short facts the default sections are built from; ignored when sections is given",
		"design": "optional; see design presets",
		"source": {
			"doctype": "DocType whose records the public may see",
			"fields": {
				"title": "field (required)",
				"meta": "up to 4 entries: a field, or {field, label?, suffix?, values?: {stored: shown}}; label is shown before the value",
				"summary": "text field",
				"image": "image field",
				"body": "detail page: long text field",
				"facts": "detail page: up to 12 entries like meta; label replaces the field's own",
			},
			"public_filter": 'which records are public, like {"published": 1} or {"status": ["in", ["Open"]]}',
			"all_public": "true instead of public_filter when every record may be public",
			"order_by": "title asc",
			"limit": "1 to 50, default 24",
			"detail_route": "listing: route of the record page, like courses/:course",
			"key": "field in the record address, default name; prefer a unique slug field",
		},
		"sections": "optional list of {kind, id?, variant?, ...slots}; replaces the archetype's default sections",
	}
