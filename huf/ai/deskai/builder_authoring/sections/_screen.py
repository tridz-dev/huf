"""A drawn product screen from a small spec: slots, checks and the window around it. The content is in ``_views``.

``screen()`` is the slot and ``window`` the block. Any section may use them: ``window(k, "screen", sec["screen"])`` in a
wide column, ``size="half"`` beside text, ``size="tile"`` inside a card. The words are all the caller's; to assistive
tech the whole drawing is one picture with a label.
"""

from __future__ import annotations

from html import escape
from typing import Any

from huf.ai.deskai.builder_authoring import design

from ._icons import choose, icon
from ._kit import Kit, S, Style, corners, rule
from ._slots import Field, check_fields, choice, clean_text, group, many, text

LABEL = "Illustration"
MAX_CELLS = 20


def _amount(value, path, error):
	if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= 1e12:
		error(path, "bad_number", "must be a number from 0 up; the drawing scales it.")
		return 0
	return value


def _clock(value, path, error):
	hours, _, minutes = str(value).partition(":")
	if hours.isdecimal() and minutes.isdecimal() and len(minutes) == 2 and int(hours) < 24 and int(minutes) < 60:
		return f"{int(hours):02d}:{minutes}"
	error(path, "bad_time", f"'{str(value)[:20]}' is not a time.", fix="Write it like 08:30.")
	return "00:00"


def _flag(value, path, error):
	if not isinstance(value, bool):
		error(path, "bad_type", "must be true or false.")
	return bool(value)


def _code(limit: int, lines: int, about: str) -> Field:
	def parse(value, path, error):
		clean = clean_text(value, path, error, limit, multiline=True).expandtabs(2)
		if clean.count("\n") >= lines:
			error(path, "too_long", f"has {clean.count(chr(10)) + 1} lines; the most is {lines}.")
		return clean

	return Field(parse, f"{about}, up to {lines} lines; write double braces with a space between")


CLOCK = Field(_clock, "time like 08:30", True)
PARTS: dict[str, Field] = {
	"title": text(50, required=True, about="name of the screen, shown in its top bar"),
	"menu": many(text(22), 3, 6, required=False),
	"tabs": many(text(20), 2, 3, required=False),
	"figures": many({"label": text(28, required=True), "value": text(12, required=True), "note": text(28)}, 1, 4, required=False),
	"chart": group({
		"title": text(50), "style": choice(("bars", "line")),
		"values": many({"label": text(12, required=True), "value": Field(_amount, "number", True)}, 4, 12),
	}, about="drawn to scale: "),
	"columns": many(text(24), 2, 5, required=False),
	"rows": many(many(text(40), 1, 5), 2, 6, required=False),
	"board": many({
		"title": text(24, required=True),
		"cards": many({"title": text(60, required=True), "note": text(40), "tag": text(18), "who": text(30)}, 1, 3),
	}, 2, 4, required=False),
	"lanes": many({
		"name": text(26, required=True), "note": text(26),
		"items": many({"title": text(40, required=True), "from": CLOCK, "to": CLOCK, "note": text(40)}, 1, 4),
	}, 2, 5, required=False),
	"stops": many({"title": text(50, required=True), "at": text(16), "note": text(40)}, 3, 6, required=False),
	"messages": many({
		"from": text(30, required=True), "text": text(220, required=True), "at": text(16),
		"mine": Field(_flag, "true for the reader's own side"),
	}, 1, 4, required=False),
	"threads": many({"name": text(30, required=True), "text": text(60), "at": text(16)}, 2, 5, required=False),
	"reply": text(60, about="text in the empty answer box"),
	"code": _code(900, 18, "code or a request that really runs"),
	"result": _code(500, 10, "what it answers"),
	"alt": text(200, about="what the drawing shows, for people who cannot see it"),
	"theme": choice(("light", "dark")),
}  # fmt: skip
# what decides the drawing -> the slots that go with it
VIEWS: dict[str, tuple[str, ...]] = {
	"code": ("code", "result"),
	"board": ("board",),
	"lanes": ("lanes",),
	"stops": ("stops", "figures"),
	"messages": ("messages", "threads", "reply"),
	"figures": ("figures", "chart", "columns", "rows"),
	"chart": ("chart", "columns", "rows"),
	"rows": ("columns", "rows"),
}
COMMON = ("title", "menu", "tabs", "alt", "theme")
ABOUT = (
	"title plus one of figures/chart/rows (dashboard or table), board, lanes (day plan by the clock), stops (route on a map), "
	"messages (inbox), code"
)


def _check(value: Any, path: str, error) -> dict:
	out = check_fields(value, PARTS, path, error)
	if not isinstance(value, dict):
		return out
	kind = view_of(out)
	if not kind:
		if not any(value.get(name) for name in VIEWS):
			error(path, "missing_slot", "the screen has nothing to show.", fix="Give one of these.", allowed=list(VIEWS))
		return out
	for name in sorted(set(out) - set(VIEWS[kind]) - set(COMMON)):
		error(f"{path}.{name}", "unused_slot", f"a screen with {kind} does not show {name}.", fix=f"It takes {', '.join(VIEWS[kind])}.")
	rows = out.get("rows") or []
	for i, row in enumerate(rows):
		wanted = len(out.get("columns") or rows[0])
		if len(row) != wanted:
			error(f"{path}.rows[{i}]", "bad_count", f"has {len(row)} cells; every row needs {wanted}.")
	if sum(len(row) for row in rows) > MAX_CELLS:
		error(f"{path}.rows", "bad_count", f"holds more than {MAX_CELLS} cells.", fix="About 12 cells read best.")
	for i, lane in enumerate(out.get("lanes") or []):
		for j, item in enumerate(lane.get("items") or []):
			if "from" in item and "to" in item and item["from"] >= item["to"]:
				error(f"{path}.lanes[{i}].items[{j}].to", "bad_time", "must be later than from.")
	return out


def screen(*, required: bool = False) -> Field:
	return Field(_check, f"a drawn product screen in your words: {ABOUT}. See product_ui", required)


def view_of(spec: dict) -> str | None:
	return next((kind for kind in VIEWS if spec.get(kind)), None)


def parts() -> dict[str, str]:
	return {f"screen.{name}": f"{'required. ' if field.required else ''}{field.spec}" for name, field in PARTS.items()}


# ------------------------------------------------------------------------------- colours
def blend(one: str, two: str, share: float) -> str:
	"""``share`` of ``one`` over ``two``, also for the colour names of a matched page."""
	if design.HEX.fullmatch(one) and design.HEX.fullmatch(two):
		return design.mix(one, two, share)
	return f"color-mix(in srgb, {one} {round(share * 100)}%, {two})"


def readable(colour: str, ground: str, fallback: str) -> str:
	both = design.HEX.fullmatch(colour) and design.HEX.fullmatch(ground)
	return design.legible(colour, ground) if both else fallback


def paint(k: Kit, theme: str = "light") -> Kit:
	"""The kit of the window: a lighter sheet than the page, so that it stands out, with its own quiet greys."""
	on = k.on("ink" if theme == "dark" else "paper")
	tone = dict(on.tone)
	if theme == "light" and design.HEX.fullmatch(tone["bg"]) and design.luminance(tone["bg"]) > 0.6:
		tone["bg"] = design.mix(design.WHITE, tone["bg"], 0.85)
	bg, fg = tone["bg"], tone["fg"]
	tone["line"] = blend(fg, bg, 0.11)
	tone["quiet"] = blend(fg, bg, 0.035 if theme == "light" else 0.06)
	tone["muted"] = readable(blend(fg, bg, 0.6), tone["quiet"], tone["muted"])
	tone["fill"] = tone["accent"]
	tone["on_fill"] = readable(bg, tone["fill"], bg)
	tone["soft"] = blend(tone["fill"], bg, 0.12)
	tone["on_soft"] = readable(tone["fill"], tone["soft"], fg)
	on.tone = tone
	return on


def write(
	k: Kit, path: str, value: Any, size: int = 13, *, weight: str = "400", muted: bool = False, colour: str | None = None,
	style: Style | None = None, **kw,
) -> dict | None:  # fmt: skip
	"""Text inside the drawing; it never becomes a heading or a link."""
	if value in (None, ""):
		return None
	look = S(
		fontFamily=k.design.font("body"), fontSize=f"{size}px", fontWeight=weight, lineHeight="1.4", display="block",
		color=colour or k.tone["muted" if muted else "fg"], minWidth="0px",
	)  # fmt: skip
	return k.node(path, "span", look | style, html=escape(str(value)), **kw)


CUT = {"overflowX": "hidden", "overflowY": "hidden", "textOverflow": "ellipsis", "whiteSpace": "nowrap"}
HIDE = Style(None, None, {"display": "none"})
NARROW = Style(None, {"display": "none"}, {"display": "none"})


def border(k: Kit, *sides: str) -> Style:
	out = Style()
	for side in sides or ("Top", "Right", "Bottom", "Left"):
		out = out | rule(side, k.tone["line"])
	return out


def around(y: int, x: int) -> dict[str, str]:
	return {"paddingTop": f"{y}px", "paddingBottom": f"{y}px", "paddingLeft": f"{x}px", "paddingRight": f"{x}px"}


def row(gap: str = "8px", **style) -> Style:
	return S(**{"display": "flex", "alignItems": "center", "columnGap": gap, "minWidth": "0px", **style})


def column(gap: str = "8px", **style) -> Style:
	return S(**{"display": "flex", "flexDirection": "column", "rowGap": gap, "minWidth": "0px", **style})


def initials(name: str) -> str:
	words = [w for w in name.replace("-", " ").split() if w[:1].isalnum()]
	return "".join(w[0] for w in (words[:1] + words[1:][-1:])).upper() or "-"


def face(k: Kit, path: str, name: str, size: int = 26) -> dict:
	"""Initials in a circle."""
	return write(
		k, path, initials(name), max(10, round(size * 0.4)), weight="600", colour=k.tone["fg"],
		style=S(
			display="flex", alignItems="center", justifyContent="center", flexShrink="0", width=f"{size}px", height=f"{size}px",
			lineHeight="1", backgroundColor=k.tone["line"],
		) | corners("999px"),
	)  # fmt: skip


# ------------------------------------------------------------------------------- the window
def window(k: Kit, path: str, spec: dict, size: str = "full", style: Style | None = None) -> dict:
	"""The screen as one block. ``full`` has a menu column, ``half`` a top bar, ``tile`` only the content."""
	from ._views import VIEW

	kind = view_of(spec)
	on = paint(k, spec.get("theme") or ("dark" if kind == "code" else "light"))
	body = VIEW[kind](on, f"{path}/view", spec, size)
	made = [body]
	if size != "tile":
		main = on.box(f"{path}/main", column("0px", flexGrow="1", flexBasis="0px"), [_bar(on, path, spec, size), body], name="Screen")
		made = [_menu(on, path, spec) if size == "full" and spec.get("menu") else None, main]
	square = k.design.radius == "0px"
	look = (
		S(
			display="flex", width="100%", boxSizing="border-box", backgroundColor=on.tone["bg"], color=on.tone["fg"], textAlign="left",
			overflowX="hidden", overflowY="hidden", alignItems="stretch",
		)
		| corners("0px" if square else "12px")
		| border(on)
	)  # fmt: skip
	if size != "tile":
		look = look | S(boxShadow="0px 1px 2px rgba(10,14,25,0.06), 0px 24px 56px -12px rgba(10,14,25,0.20)")
	label = f"{LABEL}: {spec.get('alt') or spec['title']}"
	return on.box(path, look | style, made, custom={"role": "img", "aria-label": label}, name="Product screen")


def _bar(k: Kit, path: str, spec: dict, size: str) -> dict:
	tabs = []
	for i, tab in enumerate(spec.get("tabs") or []):
		look = S(**around(4, 10), whiteSpace="nowrap") | corners("6px")
		if i == 0:
			look = look | S(backgroundColor=k.tone["bg"], boxShadow="0px 1px 2px rgba(10,14,25,0.12)")
		tabs.append(write(k, f"{path}/tab/{i}", tab, 12, weight="600" if i == 0 else "400", muted=i > 0, style=look))
	strip = S(backgroundColor=k.tone["quiet"], **around(3, 3)) | corners("8px") | HIDE
	dots = None
	if not spec.get("menu") or size != "full":
		dots = k.box(f"{path}/dots", row("6px", flexShrink="0"), [
			k.box(f"{path}/dots/{i}", S(width="9px", height="9px", backgroundColor=k.tone["line"]) | corners("99px")) for i in range(3)
		])  # fmt: skip
	title = write(k, f"{path}/title", spec["title"], 14, weight="600", style=S(**CUT))
	look = row("16px", **around(0, 20), justifyContent="space-between", minHeight="52px", boxSizing="border-box", _mobile=around(0, 16))
	return k.box(f"{path}/bar", look | border(k, "Bottom"), [
		k.box(f"{path}/name", row("14px"), [dots, title]), k.box(f"{path}/tabs", row("2px", flexShrink="0") | strip, tabs) if tabs else None,
	], name="Top bar")  # fmt: skip


def _menu(k: Kit, path: str, spec: dict) -> dict:
	made = []
	icons = choose([{"title": label} for label in spec["menu"]])
	for i, (label, name) in enumerate(zip(spec["menu"], icons, strict=True)):
		look = row("10px", **around(7, 10)) | corners("7px") | (S(backgroundColor=k.tone["soft"]) if i == 0 else S())
		colour = k.tone["on_soft" if i == 0 else "muted"]
		made.append(k.box(f"{path}/menu/{i}", look, [
			icon(k, f"{path}/menu/{i}/icon", name, 16, colour),
			write(k, f"{path}/menu/{i}/label", label, 13, weight="600" if i == 0 else "500", colour=colour, style=S(**CUT)),
		], name=label))  # fmt: skip
	look = column("2px", width="196px", flexShrink="0", boxSizing="border-box", backgroundColor=k.tone["quiet"], **around(14, 12))
	return k.box(f"{path}/menu", look | border(k, "Right") | NARROW, made, name="Menu")
