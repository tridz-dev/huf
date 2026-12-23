"""The product itself, drawn from a few words when there is no screenshot."""

from .._icons import icon
from .._kit import Kit, S, Style, fr, sections_above, tone_above
from .._screen import blend, parts, screen, window
from .._slots import check_section, describe, link, links, many, text

KIND = "product_ui"
ABOUT = (
	"A believable product screen drawn from your words; use it when there is no real picture of the software. stage: full width, under a "
	"heading, or without one right below the hero as its picture. split: text beside it."
)
VARIANTS = ("stage", "split")
FIELDS = {
	"heading": text(90),
	"lead": text(260),
	"screen": screen(required=True),
	"points": many(text(120), 2, 4, required=False),
	"action": link(),
	"note": text(120, about="small line under the screen, such as Sample data"),
}
SLOTS = {**describe(FIELDS), **parts()}


def validate(raw, ctx):
	sec = check_section(raw, ctx, KIND, VARIANTS, FIELDS)
	if sec["variant"] == "split" and not raw.get("heading"):
		ctx.error(f"{ctx.path}.heading", "missing_slot", "split needs a heading beside the screen.", fix="Add one or use variant stage.")
	return sec


def checks(k: Kit, path: str, values: list[str] | None) -> dict | None:
	"""Short statements with a tick."""
	if not values:
		return None
	made = [
		k.box(f"{path}/{i}", S(display="flex", columnGap="12px", alignItems="flex-start"), [
			icon(k, f"{path}/{i}/icon", "check", 20, stroke="2.25", style=S(marginTop="3px")), k.text(f"{path}/{i}/text", value, "body", "span"),
		], element="li")
		for i, value in enumerate(values)
	]  # fmt: skip
	look = k.stack("tight") | S(listStyleType="none", paddingLeft="0px", marginTop="0px", marginBottom="0px")
	return k.box(path, look, made, element="ul")


def compile(sec, ctx):
	k = Kit(sec, ctx)
	note = k.text("note", sec.get("note"), "small", muted=True, style=S(paddingTop="18px", textAlign="center"))
	if sec["variant"] == "split":
		side = k.box("figure", S(minWidth="0px"), [window(k, "screen", sec["screen"], "half"), note])
		say = k.box("say", k.stack(), [
			k.heading("heading", sec["heading"], width=460, lines=4), k.prose("lead", sec.get("lead"), "lead", "46ch"), checks(k, "points", sec.get("points")),
			k.quiet("action", sec.get("action"), S(alignSelf="flex-start")),
		])  # fmt: skip
		grid = k.grid(fr(5, 7), fr(1)) | S(alignItems="center", columnGap="64px", _tablet={"rowGap": "36px"})
		return k.section([k.box("grid", grid, [say, side])])
	picture = window(k, "screen", sec["screen"])
	points = k.box("under", k.gap("gap", "paddingTop"), [checks(k, "points", sec.get("points")), k.quiet("action", sec.get("action"))])
	below = points if points["children"] else None
	above = (sections_above(sec, ctx) or [{}])[-1]
	style = None
	if not sec.get("heading") and above.get("kind") in ("hero", "page_header") and not sec.get("tone"):
		style = Style(*({"paddingTop": "0px"} for _ in range(3)))
		over = k.design.tone(tone_above(sec, ctx))["bg"]
		if over != k.tone["bg"]:
			# the screen bridges the opening and the page
			style = style | S(backgroundImage=f"linear-gradient(to bottom, {over} 0px, {over} 42%, {k.tone['bg']} 42%)")
	elif k.tone_name == "surface" and not sec.get("heading"):
		style = S(backgroundColor=blend(k.tone["fg"], k.tone["bg"], 0.02))
	return k.section([k.intro(sec), picture, note, below], style=style, label=None if sec.get("heading") else sec["screen"]["title"])
