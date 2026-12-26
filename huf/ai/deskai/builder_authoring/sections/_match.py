"""Reads the look of an existing page: its faces, sizes, colours, width, rhythm and buttons.

Every value is the one the page uses most, weighted by how much text carries it. What a page does not show
falls back to the presets, scaled to what it does show.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator
from typing import Any, NamedTuple

from huf.ai.deskai.builder_authoring import design as base

_LENGTH = re.compile(r"(-?\d+(?:\.\d+)?)(px|rem)")
_RGB = re.compile(r"rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)\s*(?:[,/]\s*(1(?:\.0+)?|100%)\s*)?\)")
_VAR = re.compile(r"var\(\s*--([\w-]+)[^()]*\)")
_NAMED = {"white": "#FFFFFF", "black": "#000000"}
_NO_COLOUR = {"", "transparent", "inherit", "currentcolor", "initial", "unset", "none"}
_WEIGHTS = {
	"normal": "400",
	"medium": "500",
	"semibold": "600",
	"bold": "700",
	"extrabold": "800",
	"black": "900",
}
_MAPS = ("baseStyles", "tabletStyles", "mobileStyles")
_INHERITED = ("fontFamily", "fontSize", "fontWeight", "color", "lineHeight", "letterSpacing", "textTransform")
_CORNERS = ("borderTopLeftRadius", "borderRadius")
_TOO_WIDE = 1920


class Seen(NamedTuple):
	block: dict
	tag: str
	styles: tuple[dict, dict, dict]  # with inherited text properties, per breakpoint
	ground: str | None  # nearest background
	depth: int
	weight: int  # characters of text


def _px(value: Any) -> int | None:
	"""Pixels of a plain length, or the largest one of clamp()/min()/max()."""
	found = [float(n) * (16 if unit == "rem" else 1) for n, unit in _LENGTH.findall(str(value or ""))]
	return round(max(found)) if found else None


def _colour(value: Any) -> str | None:
	text = str(value or "").strip()
	return None if text.lower() in _NO_COLOUR or "gradient" in text or "url(" in text else text


def _ground(styles: dict) -> str | None:
	return _colour(styles.get("backgroundColor")) or _colour(styles.get("background"))


def _side(styles: dict, name: str, which: str) -> int | None:
	"""One side of padding, from its longhand or the shorthand."""
	if styles.get(f"{name}{which}") is not None:
		return _px(styles[f"{name}{which}"]) or 0
	parts = str(styles.get(name) or "").split()
	if not 1 <= len(parts) <= 4 or "(" in str(styles.get(name)):
		return None
	at = {"Top": 0, "Right": 1, "Bottom": 2, "Left": 3}[which]
	order = {1: (0, 0, 0, 0), 2: (0, 1, 0, 1), 3: (0, 1, 2, 1), 4: (0, 1, 2, 3)}[len(parts)]
	return _px(parts[order[at]]) or 0


def _walk(blocks: list, above: Seen | None = None, depth: int = 0) -> Iterator[Seen]:
	for block in blocks or []:
		if not isinstance(block, dict):
			continue
		own = [block.get(name) or {} for name in _MAPS]
		own = [own[0], {**own[0], **own[1]}, {**own[0], **own[1], **own[2]}]
		merged = []
		for i, styles in enumerate(own):
			parent = above.styles[i] if above else {}
			merged.append({**{k: parent[k] for k in _INHERITED if k in parent}, **styles})
		text = re.sub(r"<[^>]+>", "", str(block.get("innerHTML") or "")).strip()
		bound = any(
			isinstance(v, dict) and v.get("property") == "innerHTML" for v in block.get("dynamicValues") or []
		)
		seen = Seen(
			block,
			str(block.get("originalElement") or block.get("element") or "").lower(),
			(merged[0], merged[1], merged[2]),
			_ground(own[0]) or (above.ground if above else None),
			depth,
			min(len(text), 200) or (30 if bound else 0),
		)
		yield seen
		yield from _walk(block.get("children") or [], seen, depth + 1)


def _most(pairs) -> Any:
	"""Heaviest value; ties go to the one seen first."""
	count: Counter = Counter()
	for value, weight in pairs:
		if value is not None and value != "":
			count[value] += max(weight, 1)
	return count.most_common(1)[0][0] if count else None


class _Page:
	def __init__(self, tree: list[dict], tokens: dict[str, str]):
		self.tokens = {
			str(k).removeprefix("var(").removeprefix("--").rstrip(")"): v for k, v in tokens.items()
		}
		self.nodes = list(_walk(tree))
		self.sections = [n for n in self.nodes if n.depth == 1]
		self.heads = [n for n in self.nodes if re.fullmatch(r"h[1-6]", n.tag) and n.weight]
		self.buttons = [n for n in self.nodes if n.tag in ("a", "button") and self._is_button(n)]
		skip = {id(n.block) for n in (*self.heads, *self.buttons)}
		self.copy = [n for n in self.nodes if n.weight and id(n.block) not in skip]

	def _is_button(self, node: Seen) -> bool:
		styles = node.block.get("baseStyles") or {}
		padded = (_side(styles, "padding", "Left") or 0) >= 8
		return bool(_ground(styles)) and padded and not node.block.get("children")

	def value(self, colour: str | None) -> str | None:
		"""Hex of a colour for the maths, or None when only the browser knows it."""
		text = str(colour or "").strip()
		handle = _VAR.fullmatch(text)
		if handle:
			text = str(self.tokens.get(handle[1]) or "").strip()
		text = _NAMED.get(text.lower(), text)
		if re.fullmatch(r"#[0-9a-fA-F]{3}", text):
			text = "#" + "".join(c * 2 for c in text[1:])
		rgb = _RGB.fullmatch(text)
		if rgb and all(int(rgb[i]) < 256 for i in (1, 2, 3)):
			return "#{:02X}{:02X}{:02X}".format(*(int(rgb[i]) for i in (1, 2, 3)))
		return text.upper() if base.HEX.fullmatch(text) else None

	def mix(self, one: str, two: str, share: float) -> str:
		a, b = self.value(one), self.value(two)
		# a token stays a token, so the mix follows it when its value or the colour scheme changes
		if a and b and "var(" not in one + two:
			return base.mix(a, b, share)
		return f"color-mix(in srgb, {one} {round(share * 100)}%, {two})"

	def reads(self, one: str, two: str) -> bool:
		a, b = self.value(one), self.value(two)
		return not (a and b) or base.contrast(a, b) >= base.MIN_CONTRAST

	def text_on(self, ground: str, options: list[str]) -> str:
		"""First readable option, else black or white."""
		for option in options:
			if option != ground and self.reads(option, ground):
				return option
		known = self.value(ground)
		return max((base.WHITE, base.BLACK), key=lambda c: base.contrast(c, known)) if known else options[0]

	def style(self, nodes: list[Seen], name: str, at: int = 0) -> Any:
		return _most((n.styles[at].get(name), n.weight) for n in nodes)

	def size(self, nodes: list[Seen], at: int = 0) -> int | None:
		return _most((_px(n.styles[at].get("fontSize")), n.weight) for n in nodes)


def read(tree: list[dict], tokens: dict[str, str]) -> base.Design:
	page, look = _Page(tree, tokens), base.Design(dict(base.DEFAULTS))
	if not page.nodes:
		return look
	_faces(page, look)
	_sizes(page, look)
	_colours(page, look)
	_layout(page, look)
	_buttons(page, look)
	return look


def _weight(value: Any, fallback: str) -> str:
	text = str(value or "").lower()
	text = _WEIGHTS.get(text, text)
	return text if re.fullmatch(r"[1-9]00", text) else fallback


def _face(value: Any) -> str | None:
	text = str(value or "").strip()
	return text if "var(" in text else text.split(",")[0].strip().strip("'\"") or None


def _faces(page: _Page, look: base.Design) -> None:
	body = _face(page.style(page.copy, "fontFamily") or page.style(page.nodes[:1], "fontFamily"))
	big = [n for n in page.heads if n.tag in ("h1", "h2")] or page.heads
	heading = _face(page.style(big, "fontFamily")) or body
	body = body or heading or "InterVar"  # what a Builder page uses when it names no face
	look._type = {
		**look._type,
		"heading": heading or body,
		"body": body,
		"label": body,
		"weight": _weight(page.style(big, "fontWeight"), "400"),
		"strong": _weight(page.style(page.buttons, "fontWeight"), "600"),
		"tracking": str(page.style(big, "letterSpacing") or "normal"),
		"leading": str(page.style(big, "lineHeight") or "1.1"),
		"width": 0.54,
	}
	minor = [n for n in page.heads if n.tag == "h3"]
	if minor:
		look.item_style = {
			"fontFamily": _face(page.style(minor, "fontFamily")) or body,
			"fontWeight": _weight(page.style(minor, "fontWeight"), "400"),
		}
	leading = str(page.style([n for n in page.copy if n.tag == "p"] or page.copy, "lineHeight") or "")
	look.body_leading = leading if re.fullmatch(r"1(\.\d+)?|2", leading) else "1.6"
	case = page.style(big, "textTransform")
	if case in ("uppercase", "lowercase", "capitalize"):
		look.heading_style["textTransform"] = case
		if case == "uppercase":
			look._type["width"] = 0.62


def _sizes(page: _Page, look: base.Design) -> None:
	def three(nodes: list[Seen], step: str, desktop: float | None = None) -> tuple[int, int, int]:
		"""Sizes seen on the page; a breakpoint without its own size shrinks as the presets do."""
		preset = base.SIZES[step]
		first = page.size(nodes) if nodes else None
		if first is None:
			first = round(desktop or preset[0])
		out = [first]
		for at in (1, 2):
			seen = page.size(nodes, at) if nodes else None
			own = any("fontSize" in (n.block.get(m) or {}) for n in nodes for m in _MAPS[1:])
			scaled = round(first * preset[at] / preset[0])
			out.append(min(first, seen if own and seen else max(scaled, min(first, 16))))
		return out[0], out[1], out[2]

	body_nodes = [n for n in page.copy if 13 <= (_px(n.styles[0].get("fontSize")) or 0) <= 22]
	body = three(body_nodes, "body", 16)
	by_tag = {tag: [n for n in page.heads if n.tag == tag] for tag in ("h1", "h2", "h3")}
	h2_size = page.size(by_tag["h2"]) or round((page.size(by_tag["h1"]) or 72) * 0.6)
	heading = three(by_tag["h2"], "heading", h2_size)
	display = three(by_tag["h1"], "display", h2_size * 1.6)
	item = three(by_tag["h3"], "item", max(body[0] * 1.25, 18))
	middle = max(item[0], min(heading[0], round(heading[0] * 0.65)))
	small = [n for n in page.copy if 12 <= (_px(n.styles[0].get("fontSize")) or 0) < body[0]]
	look.sizes = {
		"poster": display,
		"display": display,
		"title": heading,
		"heading": heading,
		"subheading": three([], "subheading", middle),
		"item": item,
		"lead": three([], "lead", round(body[0] * 1.15)),
		"body": body,
		"small": three(small, "small", max(body[0] - 2, 13)),
		"label": three(small, "label", max(body[0] - 2, 13)),
	}


def _tone(
	page: _Page, ground: str, nodes: list[Seen], heads: list[Seen], fallback: list[str]
) -> dict[str, str]:
	here = [n for n in nodes if n.ground == ground]
	fg = _colour(page.style([n for n in heads if n.ground == ground], "color"))
	text = _colour(page.style([n for n in here if n.tag == "p"] or here, "color"))
	fg = page.text_on(ground, [c for c in (fg, text, *fallback) if c])
	line = _most(
		(_colour(v), 1)
		for n in page.nodes
		if n.ground == ground
		for k, v in (n.block.get("baseStyles") or {}).items()
		if re.fullmatch(r"border(Top|Bottom)?Color", k)
	)
	muted = text or page.mix(fg, ground, 0.72)
	return {
		"bg": ground,
		"fg": fg,
		"muted": muted if page.reads(muted, ground) else fg,
		"line": line or page.mix(fg, ground, 0.18),
	}


def _colours(page: _Page, look: base.Design) -> None:
	root = page.nodes[0]
	grounds = [(n.ground, sum(m.weight for m in _walk([n.block]))) for n in page.sections if n.ground]
	paper_bg = _ground(root.styles[0]) or _most(grounds) or base.WHITE
	inherited = [c for c in (_colour(root.styles[0].get("color")),) if c]
	paper = _tone(page, paper_bg, page.copy, page.heads, [*inherited, base.BLACK, base.WHITE])
	paper_like = {paper["fg"], paper["muted"]}

	surface = ink = None
	for ground, _ in Counter(g for g, _ in grounds if g != paper_bg).most_common():
		tone = _tone(page, ground, page.copy, page.heads, [paper["fg"], paper_bg])
		if tone["fg"] in paper_like:
			surface = surface or tone
		else:
			ink = ink or tone
	surface = surface or _tone(page, page.mix(paper["fg"], paper_bg, 0.05), [], [], [paper["fg"]])
	ink = ink or _tone(page, paper["fg"], [], [], [paper_bg])

	fills = [(_ground(n.styles[0]), n) for n in page.buttons]
	fill = _most((g, 1) for g, n in fills if n.ground)
	links = [n for n in page.copy if n.tag == "a"]
	accent = fill or _colour(page.style(links, "color")) or paper["fg"]
	label = _most((_colour(n.styles[0].get("color")), 1) for g, n in fills if g == accent)
	on_accent = page.text_on(accent, [c for c in (label, paper_bg, paper["fg"]) if c])
	band = {"bg": accent, "fg": on_accent, "muted": on_accent, "line": page.mix(on_accent, accent, 0.3)}

	for tone in (paper, surface, ink, band):
		plain = tone is band or accent == tone["bg"] or not page.reads(accent, tone["bg"])
		tone["accent"] = tone["fg"] if plain else accent
		same = tone is band or accent == tone["bg"]
		tone["button"] = tone["fg"] if same else accent
		tone["on_button"] = tone["bg"] if same else on_accent
	look._tones = {"paper": paper, "surface": surface, "ink": ink, "accent": band}


def _layout(page: _Page, look: base.Design) -> None:
	# header and footer have their own, tighter padding
	body = [n for n in page.sections if n.tag not in ("header", "footer", "nav")] or page.sections
	pads: list[int | None] = []
	for at in range(3):
		values = [_side(n.styles[at], "padding", s) for n in body for s in ("Top", "Bottom")]
		pads.append(_most((v, 1) for v in values if v))
	if pads[0]:
		preset = base._SECTION["balanced"]
		own = [any(k.startswith("padding") for n in body for k in n.block.get(m) or {}) for m in _MAPS[1:]]
		tablet = pads[1] if any(own) and pads[1] else round(pads[0] * preset[1] / preset[0])
		phone = pads[2] if any(own) and pads[2] else round(pads[0] * preset[2] / preset[0])
		look.section = (pads[0], tablet, phone)
		look.factor = max(0.7, min(1.25, pads[0] / preset[0]))

	widths, gutters = [], []
	for section in body:
		outer = [_side(section.styles[at], "padding", "Left") for at in range(3)]
		wide = [
			n
			for n in _walk([section.block])
			if n.depth <= 2 and 600 <= (_px(n.styles[0].get("maxWidth")) or 0) <= _TOO_WIDE
		]
		if wide:
			inner = [_side(wide[0].styles[at], "padding", "Left") or 0 for at in range(3)]
			widths.append((_px(wide[0].styles[0]["maxWidth"]) - 2 * inner[0], 1))
			sides = [(outer[at] or 0) + inner[at] for at in range(3)]
		else:
			sides = [side or 0 for side in outer]
		if sides[0]:
			gutters.append((tuple(sides), 1))
	look.width = _most(widths) or look.width
	sides = _most(gutters)
	if sides:
		# a page that forgot the phone still gets a usable margin there
		look.gutter = (sides[0], min(sides[1] or 32, 64), min(sides[2] or 20, 28))

	shapes = [n for n in page.nodes if n not in page.buttons and n.depth > 1]
	rounded = [
		(n.styles[0].get(c), 1) for n in shapes for c in _CORNERS if _px(n.styles[0].get(c)) is not None
	]
	radius = _most((v, w) for v, w in rounded if len(str(v).split()) == 1 and _px(v) < 100)
	look.radius = str(radius) if radius else "0px"


def _buttons(page: _Page, look: base.Design) -> None:
	corner = page.style(page.buttons, "borderTopLeftRadius") or page.style(page.buttons, "borderRadius")
	look.button_radius = (
		str(corner) if corner and len(str(corner).split()) == 1 else "0px" if page.buttons else look.radius
	)
	for name in ("textTransform", "letterSpacing", "fontSize", "fontWeight"):
		value = page.style(page.buttons, name)
		if value and (name != "fontSize" or _px(value)):
			look.button_style[name] = str(value)
	face = _face(page.style(page.buttons, "fontFamily"))
	if face:
		look.button_style["fontFamily"] = face
	for side in ("Left", "Right"):
		width = _most((_side(n.styles[0], "padding", side), 1) for n in page.buttons)
		if width:
			look.button_style[f"padding{side}"] = f"{width}px"
	if page.buttons:
		high = _most(
			(
				(_side(n.styles[0], "padding", "Top") or 0) * 2
				+ (_px(n.styles[0].get("fontSize")) or 16) * 1.4,
				1,
			)
			for n in page.buttons
		)
		look.button_style["minHeight"] = f"{max(44, min(64, round(high)))}px"
