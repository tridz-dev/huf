"""Deterministic quality checks over a compiled Builder page. No browser, no network, no database.

Same finding shape as ``checks.py``: {check, severity, where, message, fix}.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from html import unescape
from itertools import pairwise
from typing import Any

from huf.ai.deskai.builder_authoring.design import HEX, MIN_CONTRAST, contrast
from huf.ai.deskai.builder_authoring.style.families import MAX_JUMP
from huf.ai.deskai.quality.checks import finding

LARGE_CONTRAST = 3.0
PHONE = 360  # content width of a small phone, px
MIN_DESCRIPTION, MAX_DESCRIPTION, MAX_TITLE = 50, 160, 65
_PLACEHOLDER = re.compile(
	r"lorem ipsum|dolor sit amet|\b(?:tbd|todo|fixme|xxx+)\b|your (?:company|brand|business|name|text|heading|title)(?: name)? here"
	r"|placeholder text|\binsert (?:your|text|copy|image)\b|\[(?:your|insert|add)\b[^\]]*\]|example\.com/image",
	re.I,
)
_STOCK = re.compile(
	r"\b(?:elevate|unlock|seamless(?:ly)?|effortless(?:ly)?|empower(?:s|ing)?|cutting[- ]edge|game[- ]chang\w+)\b"
	r"|crafted with care|look no further|your journey starts|more than just|take .{3,30} to the next level",
	re.I,
)
_TAGS = re.compile(r"<[^>]+>")
_PX = re.compile(r"^(\d+(?:\.\d+)?)px$")
_HREF = re.compile(r"""<a\b[^>]*\bhref=["']([^"']*)["']""", re.I)
_LINE = re.compile(r"^(\d+(?:\.\d+)?)(ch|px)$")
MAX_LINE = 80
_FIXED = ("width", "minWidth")


def _walk(nodes: list, path: tuple[dict, ...] = ()) -> Iterator[tuple[dict, tuple[dict, ...]]]:
	for node in nodes or []:
		if isinstance(node, dict):
			yield node, path
			yield from _walk(node.get("children") or [], (*path, node))


def _tag(node: dict) -> str:
	return str(node.get("originalElement") or node.get("element") or "").lower()


def _text(node: dict) -> str:
	return " ".join(unescape(_TAGS.sub(" ", str(node.get("innerHTML") or ""))).split())


def _where(node: dict, path: tuple[dict, ...]) -> str:
	"""The section's layer name and the block id, so the finding can be used in a patch."""
	names = [p.get("blockName") for p in (*path[1:], node) if p.get("blockName")]
	return f"{names[0]} #{node.get('blockId')}" if names else f"#{node.get('blockId')}"


def _bound(node: dict, prop: str) -> bool:
	return any(isinstance(v, Mapping) and v.get("property") == prop for v in node.get("dynamicValues") or [])


def _condition(node: dict, path: tuple[dict, ...]) -> str | None:
	for item in (node, *reversed(path)):
		rule = item.get("visibilityCondition")
		if rule:
			return str(rule.get("key") if isinstance(rule, Mapping) else rule)
	return None


def _px(value: Any) -> float | None:
	match = _PX.match(str(value or "").strip())
	return float(match.group(1)) if match else None


# ------------------------------------------------------------------------------- checks
def check_headings(nodes: list, where: str) -> list[dict]:
	out = []
	# a record page holds one h1 for the found state and one for the missing state; only one of them renders
	h1s = [(n, p) for n, p in nodes if _tag(n) == "h1"]
	always = [n for n, p in h1s if _condition(n, p) not in ("found", "missing")]
	states = [_condition(n, p) for n, p in h1s if _condition(n, p) in ("found", "missing")]
	most = len(always) + max((states.count(s) for s in ("found", "missing")), default=0)
	if most != 1:
		out.append(
			finding(
				"h1_count",
				where,
				f"The page shows {most} main headings (h1); it needs exactly one.",
				"Keep one hero, page_header or record_header."
				if most
				else "Start with a hero, page_header or record_header.",
			)
		)
	last = 0
	for node, path in nodes:
		tag = _tag(node)
		if not re.fullmatch(r"h[1-6]", tag):
			continue
		level = int(tag[1])
		if last and level > last + 1:
			out.append(
				finding(
					"heading_order",
					_where(node, path),
					f"Heading '{_text(node)[:50]}' jumps from h{last} to h{level}.",
					f"Use h{last + 1}.",
				)
			)
		last = level
	return out


def check_images(nodes: list) -> list[dict]:
	out = []
	for node, path in nodes:
		if _tag(node) != "img":
			continue
		attrs = {**(node.get("attributes") or {}), **(node.get("customAttributes") or {})}
		# an empty alt is a deliberate choice for a picture inside a link that already has a text
		decorative = attrs.get("alt") == "" and any(_tag(p) == "a" for p in path)
		if not _bound(node, "alt") and not attrs.get("alt") and not decorative:
			out.append(
				finding(
					"image_alt",
					_where(node, path),
					"This picture has no alternative text.",
					"Say what it shows in alt.",
				)
			)
		if not _bound(node, "src") and not attrs.get("src"):
			out.append(
				finding(
					"image_source",
					_where(node, path),
					"This picture has no address.",
					"Set src or remove the block.",
				)
			)
	return out


def check_links(nodes: list, where: str) -> list[dict]:
	out = []
	ids = {str((n.get("customAttributes") or {}).get("id") or "") for n, _ in nodes} - {""}
	for node, path in nodes:
		targets = _HREF.findall(str(node.get("innerHTML") or ""))
		if _tag(node) == "a" and not _bound(node, "href"):
			targets.append(str((node.get("attributes") or {}).get("href") or ""))
		for target in targets:
			label = _text(node)[:40]
			if target.strip() in ("", "#") or target.lower().startswith("javascript:"):
				message, fix = f"Link '{label}' goes nowhere.", "Give it a real address or remove it."
			elif target.startswith("#") and target[1:] not in ids:
				message, fix = (
					f"Link '{label}' points to {target}, which is not on this page.",
					f"Use one of: {', '.join(sorted(ids))}.",
				)
			else:
				continue
			out.append(finding("dead_link", _where(node, path), message, fix))
	return out


def check_copy(nodes: list) -> list[dict]:
	out = []
	for node, path in nodes:
		words = _text(node)
		match = _PLACEHOLDER.search(words)
		if match:
			out.append(
				finding(
					"placeholder_text",
					_where(node, path),
					f"Placeholder text is left: '{match.group(0)}'.",
					"Write the real text or remove the block.",
				)
			)
		match = _STOCK.search(words)
		if match:
			out.append(
				finding(
					"stock_phrase",
					_where(node, path),
					f"'{match.group(0)}' is a stock phrase.",
					"Say what actually happens, in plain words.",
				)
			)
	return out


def check_meta(meta: Mapping[str, Any] | None, where: str) -> list[dict]:
	meta, out = meta or {}, []
	title = str(meta.get("title") or meta.get("page_title") or "").strip()
	description = str(meta.get("description") or meta.get("meta_description") or "").strip()
	if not title or title == "My Page":
		out.append(finding("meta_title", where, "The page has no title.", "Set title."))
	elif len(title) > MAX_TITLE:
		out.append(
			finding(
				"meta_title",
				where,
				f"The title has {len(title)} characters; search results cut it near {MAX_TITLE}.",
				"Shorten it.",
			)
		)
	if not description:
		out.append(
			finding(
				"meta_description",
				where,
				"The page has no meta description.",
				"Set meta.description to one or two sentences.",
			)
		)
	elif len(description) > MAX_DESCRIPTION:
		out.append(
			finding(
				"meta_description",
				where,
				f"The meta description has {len(description)} characters.",
				f"Keep it to {MAX_DESCRIPTION}.",
			)
		)
	return out


def section_look(block: dict) -> tuple[str, str] | None:
	"""(kind, variant) stamped on a compiled section."""
	stamp = str((block.get("customAttributes") or {}).get("data-section") or "")
	kind, _, variant = stamp.partition(":")
	return (kind, variant) if kind else None


def check_rhythm(sections: list[dict]) -> list[dict]:
	out = []
	for before, after in pairwise(sections):
		look = section_look(after)
		if look and look == section_look(before):
			out.append(
				finding(
					"repeated_section",
					_where(after, ({},)),
					f"Two {look[0]} sections with variant {look[1]} follow each other.",
					"Use another variant, merge them, or put a different section between them.",
				)
			)
	return out


def check_bands(blocks: list[dict]) -> list[dict]:
	"""Two coloured bands of the same colour read as one section."""
	out = []
	for root in blocks or []:
		page = (root.get("baseStyles") or {}).get("backgroundColor") or "#FFFFFF"
		bands = [s for s in root.get("children") or [] if isinstance(s, dict)]
		for before, after in pairwise(bands):
			one, two = ((s.get("baseStyles") or {}).get("backgroundColor") for s in (before, after))
			if (
				one
				and one == two
				and str(one).upper() != str(page).upper()
				and section_look(after) != section_look(before)
				and (section_look(before) or ("",))[0] != "nav"  # a header and the opening are one masthead
			):
				out.append(
					finding(
						"merged_bands",
						_where(after, ({},)),
						"This section has the same coloured background as the one above, so the two look like one.",
						"Give one of them another tone.",
					)
				)
	return out


def check_contrast(nodes: list) -> list[dict]:
	"""Text colour against the nearest background. Text over a picture is skipped: its colour is unknown."""
	out, seen = [], set()
	for node, path in nodes:
		if not _text(node) and not _bound(node, "innerHTML"):
			continue
		chain = [node, *reversed(path)]
		if any(_over_picture(p, parent) for p, parent in pairwise(chain)):
			continue
		fg = next((c for c in ((n.get("baseStyles") or {}).get("color") for n in chain) if c), None)
		bg = next(
			(c for c in ((n.get("baseStyles") or {}).get("backgroundColor") for n in chain) if c), "#FFFFFF"
		)
		if not (isinstance(fg, str) and HEX.fullmatch(fg) and isinstance(bg, str) and HEX.fullmatch(bg)):
			continue
		size = next((s for s in (_px((n.get("baseStyles") or {}).get("fontSize")) for n in chain) if s), 16)
		needed = LARGE_CONTRAST if size >= 24 else MIN_CONTRAST
		ratio = contrast(fg, bg)
		if ratio < needed and (fg, bg) not in seen:
			seen.add((fg, bg))
			out.append(
				finding(
					"contrast",
					_where(node, path),
					f"Text {fg} on {bg} has a contrast of {ratio:.1f}:1; it needs {needed}:1.",
					"Use the section's tone colours, or a darker text colour.",
				)
			)
	return out


def _over_picture(node: dict, parent: dict) -> bool:
	return any(
		child is not node
		and (child.get("baseStyles") or {}).get("position") == "absolute"
		and (_tag(child) == "img" or "backgroundImage" in (child.get("baseStyles") or {}))
		for child in parent.get("children") or []
	)


def check_widths(nodes: list) -> list[dict]:
	"""Fixed widths and column grids that a phone cannot show."""
	out = []
	for node, path in nodes:
		base, tablet, mobile = (node.get(k) or {} for k in ("baseStyles", "tabletStyles", "mobileStyles"))
		if any((n.get("mobileStyles") or {}).get("display") == "none" for n in (node, *path)):
			continue
		for prop in _FIXED:
			value = mobile.get(prop, tablet.get(prop, base.get(prop)))
			width = _px(value)
			if width and width > PHONE:
				out.append(
					finding(
						"fixed_width",
						_where(node, path),
						f"{prop} {value} is wider than a phone.",
						f"Set {prop} for mobile, for example 100%.",
					)
				)
		columns = str(
			mobile.get(
				"gridTemplateColumns", tablet.get("gridTemplateColumns", base.get("gridTemplateColumns"))
			)
			or ""
		)
		tracks = (
			len(re.sub(r"\([^()]*\)", "", columns).split())
			if "repeat(" not in columns
			else int(re.search(r"repeat\((\d+|)", columns).group(1) or 1)
		)
		if tracks > 2:
			out.append(
				finding(
					"phone_columns",
					_where(node, path),
					f"{tracks} columns stay side by side on a phone.",
					"Set one or two columns for mobile.",
				)
			)
	return out


def check_support(nodes: list) -> list[dict]:
	"""A heading and the text right under it: too far apart in size and the text reads as a footnote."""
	out = []
	for node, path in nodes:
		inside = [c for c in node.get("children") or [] if isinstance(c, dict)]
		for head, text in pairwise(inside):
			if not re.fullmatch(r"h[1-3]", _tag(head)) or _tag(text) != "p":
				continue
			big, small = (_px((n.get("baseStyles") or {}).get("fontSize")) for n in (head, text))
			if big and small and big / small > MAX_JUMP:
				out.append(
					finding(
						"support_size",
						_where(text, (*path, node)),
						f"{small:g}px text under a {big:g}px heading is {big / small:.1f} times smaller; it reads as a footnote.",
						f"Use at least {big / MAX_JUMP:.0f}px, or a smaller heading.",
					)
				)
	return out


def check_measure(nodes: list) -> list[dict]:
	"""Long text without a limit on its line length."""
	out = []
	for node, path in nodes:
		if _tag(node) != "p" or len(_text(node)) < 180:
			continue
		limits = [(n.get("baseStyles") or {}).get("maxWidth") for n in (node, *path[2:])]
		wide = [float(m.group(1)) * (1 if m.group(2) == "ch" else 0.11) for v in limits if (m := _LINE.match(str(v or "")))]
		if not wide or min(wide) > MAX_LINE:
			out.append(
				finding(
					"long_line", _where(node, path), "This text runs wider than about 80 characters a line.", "Set maxWidth to 65ch."
				)
			)
	return out


def check_page(
	blocks: list[dict], *, route: str = "", meta: Mapping[str, Any] | None = None, styled: bool = False
) -> list[dict]:
	"""Every static check on one page. ``blocks`` is the page tree: a list with the body root. ``styled``: the page follows
	a style family, so the rules of its scale apply too."""
	where = route or "page"
	nodes = list(_walk(blocks))
	sections = [s for root in blocks or [] for s in root.get("children") or [] if isinstance(s, dict)]
	return [
		*check_headings(nodes, where),
		*check_meta(meta, where),
		*check_images(nodes),
		*check_links(nodes, where),
		*check_copy(nodes),
		*check_rhythm(sections),
		*check_bands(blocks),
		*check_contrast(nodes),
		*check_widths(nodes),
		*((*check_support(nodes), *check_measure(nodes)) if styled else ()),
	]
