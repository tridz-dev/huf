# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""``huf_page_guide``: one screen per surface, and one card per topic.

Prose comes from the ``huf_page_authoring`` skill, so the tool and the skill never differ. Archetypes, sections,
blocks and presets are read from the live registries, so a new section is documented the moment it exists.
"""

from __future__ import annotations

import difflib
import json
import re
from collections.abc import Mapping
from typing import Any

from huf.ai.external.pages.errors import PageError, row
from huf.ai.external.pages.skill import sections as cards

COMMON = ("publish", "errors")
TOPICS = {
	"studio": ("archetypes", "blocks", "data", "design", "patch", "plan", *COMMON),
	"builder": ("archetypes", "sections", "data", "design", "patch", *COMMON),
}
# What an archetype cannot do without, beyond the keys every page needs. Checked against the compiler in the tests.
STUDIO_NEEDS = {
	"work_queue": "",
	"browse_detail": "a text field to search",
	"overview": "group_by",
	"board": "group_by = a Select field",
	"schedule": "date_field",
	"entry": "",
	"record": 'a route with one parameter, "/customers/:customer", and a list page with opens; send both in pages',
}
# How to write optional parameters that the overview text does not explain. Shown only when the compiler has them.
STUDIO_PARAMS = {
	"opens": '"/customers/:customer", a click on a row opens that record page',
	"load_more": "true for long lists",
	"filter_field": "Select field for filter chips",
	"back": "record: route of the list",
	"related": "record: [{doctype, title, fields, opens?}], up to 3",
}
# Section kinds whose slots are left to their own topic; every kind an archetype requires stays on the screen.
RARE = (
	"media", "not_found", "quotes", "record_body", "showcase", "stats", "team", "timeline",
	"product_ui", "comparison", "integrations", "service_list", "logo_strip",
)
OVERVIEW_EXAMPLE = "listing"
_LINK, _IMAGE = {"label", "href"}, {"src", "alt"}


# ------------------------------------------------------------------ compact signatures
def _split(text: str) -> list[str]:
	"""Split ``a: x; b: {c: y; d: z}`` at the top level only."""
	parts, depth, start = [], 0, 0
	for index, char in enumerate(text):
		depth += (char == "{") - (char == "}")
		if char == ";" and depth == 0:
			parts.append(text[start:index].strip())
			start = index + 1
	return [*parts, text[start:].strip()]


def signature(spec: str) -> str:
	"""A slot description as a short signature: ``list of 2-4: {title: ...; body?: ...}`` -> ``[2-4]{title, body?}``."""
	spec = spec.removeprefix("required. ")
	many = re.match(r"list of (\d+-\d+): (.*)$", spec, re.S)
	if many:
		return f"[{many.group(1)}]{signature(many.group(2))}"
	start, end = spec.find("{"), spec.rfind("}")
	if start < 0 or end < start:
		options = re.match(r"^(\w+(?: \| \w+)+)", spec)
		return f"={options.group(1).replace(' ', '')}" if options else ""
	names = []
	for part in _split(spec[start + 1 : end]):
		found = re.match(r"^(\w+)(\??): (.*)$", part, re.S)
		if found:
			names.append((found.group(1), found.group(2), signature(found.group(3))))
	keys = {name for name, _, _ in names}
	if keys == _LINK:
		return ":link"
	if keys == _IMAGE:
		return ":image"
	return "{" + ", ".join(f"{name}{optional}{_tidy(name, inner)}" for name, optional, inner in names) + "}"


def _tidy(name: str, inner: str) -> str:
	return "" if inner == f":{name}" else inner


def _slots(slots: Mapping[str, str]) -> str:
	return ", ".join(
		f"{name}{'*' if str(spec).startswith('required') else ''}{_tidy(name, signature(str(spec)))}"
		for name, spec in slots.items()
	)


def _names(value: Any) -> list[str]:
	return [str(name) for name in value] if isinstance(value, Mapping | list | tuple) else []


# ------------------------------------------------------------------ studio
def studio_archetypes() -> str:
	from huf.ai.deskai.studio_authoring import archetypes, patterns

	alias = {target: name for name, target in archetypes.ALIASES.items()}
	lines = []
	for name in archetypes.ARCHETYPES:
		about = (getattr(patterns.REGISTRY.get(name), "__doc__", None) or "").strip().split("\n")[0].rstrip(".")
		needs = STUDIO_NEEDS.get(name)
		lines.append(f"- {name}{f' ({alias[name]})' if name in alias else ''}: {about}" + (f". Needs {needs}" if needs else ""))
	return "\n".join(lines)


def studio_params() -> str:
	"""Optional parameters of the live compiler that the prose does not name."""
	from huf.ai.deskai.studio_authoring import archetypes

	known = cards()["studio"]
	more = [name for name in sorted(archetypes.OPTIONAL) if f"`{name}`" not in known and name != "app_title"]
	return "; ".join(f"`{name}`" + (f" ({STUDIO_PARAMS[name]})" if name in STUDIO_PARAMS else "") for name in more)


def _studio_blocks() -> list[str]:
	from huf.ai.deskai.studio_authoring import schema

	return [f"- {part.strip()}" for part in schema._flat_block()["description"].split(": ", 1)[1].split(" | ")]


# ------------------------------------------------------------------ builder
def _catalog() -> dict[str, Any]:
	from huf.ai.external.pages import builder

	return builder.catalog()


def _kinds(catalog: Mapping[str, Any]) -> dict[str, Any]:
	return dict(catalog.get("sections") or {})


def _builder_kinds_of_page(catalog: Mapping[str, Any]) -> dict[str, Any]:
	found = catalog.get("archetypes") or {}
	return dict(found.get("list") or {})


def builder_archetypes(catalog: Mapping[str, Any], *, full: bool = False) -> str:
	"""One line per archetype: the sections it always has and what its content must hold; ``full`` adds its purpose."""
	lines = []
	for name, info in _builder_kinds_of_page(catalog).items():
		always = [kind for kind in info.get("always") or [] if full or kind not in ("nav", "footer")]
		about = re.sub(r",? like [^.]*", "", str(info.get("about") or "")).rstrip(".")
		line = f"- {name}: {about}. Has {', '.join(always)}" if full else f"- {name}: {', '.join(always)}"
		if info.get("needs_one_of"):
			line += f"{'. Needs' if full else ' +'} one of {', '.join(info['needs_one_of'])}"
		if full and info.get("when_given"):
			line += f". Adds when content has it: {', '.join(info['when_given'])}"
		lines.append(line)
	return "\n".join(lines)


def _archetype_card(catalog: Mapping[str, Any]) -> str:
	about = str((catalog.get("archetypes") or {}).get("content") or "").rstrip(".")
	return f"{builder_archetypes(catalog, full=True)}\n\ncontent: {about}."


def _variants(info: Mapping[str, Any]) -> str:
	names = info.get("variants") or []
	return f" ({'|'.join(names)})" if len(names) > 1 else ""


def builder_sections(catalog: Mapping[str, Any], *, leave_out: tuple[str, ...] = ()) -> str:
	return "\n".join(
		f"- {kind}{_variants(info)}: {_slots(info.get('slots') or {})}".replace(": heading, lead, ", ": +, ", 1)
		for kind, info in _kinds(catalog).items()
		if kind not in leave_out
	)


def _presets(catalog: Mapping[str, Any], *, full: bool = False) -> str:
	design = catalog.get("design") or {}
	if full:
		return "\n".join(
			f"- {key}: " + ("; ".join(f"{n}: {t}" for n, t in value.items()) if isinstance(value, Mapping) else ", ".join(_names(value)))
			for key, value in design.items()
		)
	keys = [key for key in ("palette", "type", "density", "radius") if key in design]
	return "; ".join(f"{key} {'|'.join(_names(design[key]))}" for key in keys)


def _example(name: str) -> dict[str, Any] | None:
	from huf.ai.external.pages import builder

	return builder.example(name)


def _example_names() -> list[str]:
	from huf.ai.external.pages import builder

	return [f"example:{name}" for name in builder.example_names()]


def _compact(value: Any) -> str:
	return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def _section_card(kind: str, info: Mapping[str, Any]) -> str:
	plain = {name: re.sub(r", like '[^']*'", "", str(spec)) for name, spec in (info.get("slots") or {}).items()}
	slots = "\n".join(f"- {name}: {spec}" for name, spec in plain.items())
	about = f": {info['about']}" if info.get("about") else ""
	return f"{kind}{about}\nvariants: {', '.join(info.get('variants') or [])} (first is the default)\n{slots}"


# ------------------------------------------------------------------ rendering
def overview(surface: str) -> str:
	text = cards()
	if surface == "studio":
		more = studio_params()
		middle = (f"Also optional: {more}.\n\n" if more else "") + f"Archetypes:\n{studio_archetypes()}"
	else:
		catalog = _catalog()
		middle = (
			f"Archetypes and their sections:\n{builder_archetypes(catalog)}\n\nDesign: {_presets(catalog)}\n\n"
			"Sections: kind (variants): slots. * required, ? optional, [n-m] list, link={label, href}, "
			f"image={{src, alt}}, + = heading, lead\n{builder_sections(catalog, leave_out=RARE)}\n"
			f"- slots on request (topics:[kind]): {', '.join(kind for kind in RARE if kind in _kinds(catalog))}"
		)
	if surface == "studio":
		example = text["studio example"].removeprefix("```json\n").removesuffix("\n```")
	else:
		example = _compact((_example(OVERVIEW_EXAMPLE) or {}).get("spec"))
	topics = list(TOPICS[surface])
	if surface == "builder":
		topics.append(f"example:<{'|'.join(name.removeprefix('example:') for name in _example_names())}>")
	return "\n\n".join(
		[
			f"# Pages with Huf: {surface}", text["flow"], f"## Spec\n{text[surface]}", middle,
			f"## Example\n{example}", f"Topics: {', '.join(topics)}",
		]
	)


def _topic(surface: str, topic: str) -> str | None:
	text = cards()
	if surface == "studio":
		from huf.ai.deskai.studio_authoring import archetypes

		if topic == "archetypes" or topic in archetypes.ARCHETYPES or topic in archetypes.ALIASES:
			return studio_archetypes()
		if topic == "blocks":
			return "\n".join(_studio_blocks())
		named = [line for line in _studio_blocks() if line.startswith(f"- {topic}:")]
		if named:
			return named[0][2:]
	else:
		catalog = _catalog()
		kinds = _kinds(catalog)
		if topic.startswith("example:"):
			found = _example(topic.removeprefix("example:").replace("_", "-"))
			return f"{found['when']}\nLearn the shape; write your own copy.\n{_compact(found['spec'])}" if found else None
		if topic in kinds:
			return _section_card(topic, kinds[topic])
		if topic == "sections":
			return "\n\n".join(_section_card(kind, info) for kind, info in kinds.items())
		if topic == "archetypes" or topic in _builder_kinds_of_page(catalog):
			return _archetype_card(catalog)
		if topic == "design":
			return f"{text['builder design']}\n\nPresets:\n{_presets(catalog, full=True)}"
	return text.get(f"{surface} {topic}") or (text[topic] if topic in COMMON else None)


def render_all(surface: str, topics: list[str]) -> str:
	"""The overview, or the asked cards in one answer. An unknown topic is named without losing the others."""
	if not topics:
		return overview(surface)
	names = list(dict.fromkeys(topics))
	if len(names) == 1:
		return render(surface, None if names[0] == "overview" else names[0])
	parts, unknown = [], []
	for name in names:
		try:
			parts.append(f"## {name}\n{render(surface, None if name == 'overview' else name)}")
		except PageError as err:
			unknown.append(f"{name!r}: {err.errors[0].get('fix') or 'no such topic.'}")
	if not parts:
		return render(surface, names[0])
	return "\n\n".join([*parts, *([f"Unknown topics: {' '.join(unknown)}"] if unknown else [])])


def render(surface: str, topic: str | None = None) -> str:
	if not topic:
		return overview(surface)
	name = re.sub(r"[\s-]+", "_", topic.strip().casefold())
	card = _topic(surface, name)
	if card:
		return card
	allowed = [*TOPICS[surface], *([*_example_names(), *_names(_kinds(_catalog()))] if surface == "builder" else [])]
	close = difflib.get_close_matches(name, allowed, n=1)
	raise PageError(
		"unknown_topic", f"There is no guide topic {topic[:60]!r} for {surface}.",
		[row("topic", "unknown_topic", "Unknown topic.", f"Use '{close[0]}'." if close else None, allowed)],
	)


def reference() -> str:
	"""The generated lists, appended to the skill's instructions. Builder is left out where it cannot be read."""
	parts = [f"## Studio archetypes\n\n{studio_archetypes()}", "## Studio blocks\n\n" + "\n".join(_studio_blocks())]
	try:
		catalog = _catalog()
	except Exception:  # noqa: BLE001 - the skill must sync on any site
		return "\n\n".join(parts) + "\n"
	parts += [
		f"## Builder archetypes\n\n{_archetype_card(catalog)}",
		f"## Builder presets\n\n{_presets(catalog)}",
		"## Builder sections\n\n* required, ? optional, [n-m] list, link={label, href}, image={src, alt}, + = heading, lead\n\n"
		+ builder_sections(catalog),
		f"## Builder example\n\n```json\n{_compact((_example(OVERVIEW_EXAMPLE) or {}).get('spec'))}\n```",
	]
	return "\n\n".join(parts) + "\n"
