"""Options side by side."""

from html import escape

from .._grid import close
from .._icons import icon
from .._kit import Kit, S, Style, corners, rule
from .._screen import blend, readable
from ... import design
from .._slots import Field, check_section, clean_text, describe, flag, many, text

KIND = "comparison"
ABOUT = "A table of options against the same questions: plans, or this way against the old way. Two to four options; compare with true facts only."
VARIANTS = ("table",)


def _value(value, path, error):
	return value if isinstance(value, bool) else clean_text(value, path, error, 60)


OPTION = {"name": text(30, required=True), "note": text(40, about="price or one fact"), "featured": flag("tint this column; at most one")}
ROW = {
	"label": text(70, required=True),
	"note": text(120),
	"values": many(Field(_value, "true, false or text up to 60 characters", True), 2, 4),
}
FIELDS = {
	"heading": text(90),
	"lead": text(260),
	"options": many(OPTION, 2, 4),
	"rows": many(ROW, 2, 14),
	"note": text(200, about="source or date of the facts"),
}
SLOTS = describe(FIELDS)


def validate(raw, ctx):
	sec = check_section(raw, ctx, KIND, VARIANTS, FIELDS)
	options = sec.get("options") or []
	if sum(1 for option in options if option.get("featured")) > 1:
		ctx.error(f"{ctx.path}.options", "bad_count", "only one option can be featured.")
	for i, one in enumerate(sec.get("rows") or []):
		if one.get("values") and len(one["values"]) != len(options):
			ctx.error(f"{ctx.path}.rows[{i}].values", "bad_count", f"has {len(one['values'])} values for {len(options)} options.")
	return sec


def compile(sec, ctx):
	"""Rows are flex lines with table roles: on a phone the question takes its own line and the answers stay in columns."""
	k = Kit(sec, ctx)
	options = sec["options"]
	chosen = next((i for i, option in enumerate(options) if option.get("featured")), None)
	tint = blend(k.tone["accent"], k.tone["bg"], 0.07)
	line = S(display="flex", alignItems="stretch", _mobile={"flexWrap": "wrap"})
	first = S(flexGrow="1.7", flexBasis="0px", boxSizing="border-box", paddingRight="24px", paddingTop="16px", paddingBottom="16px", _mobile={"flexBasis": "100%", "paddingBottom": "0px", "paddingTop": "16px"})
	cell = S(flexGrow="1", flexBasis="0px", minWidth="0px", boxSizing="border-box", paddingTop="16px", paddingBottom="16px", paddingLeft="20px", paddingRight="12px", _mobile={"paddingLeft": "10px", "paddingRight": "6px", "paddingTop": "10px", "paddingBottom": "14px"})

	def shade(i: int) -> Style:
		return S(backgroundColor=tint) if i == chosen else S()

	def quiet(i: int) -> str:
		"""Muted copy that stays legible on the ground it sits on (the tint in the featured column, else the section)."""
		ground = tint if i == chosen else k.tone["bg"]
		return readable(k.tone["muted"], ground, k.tone["fg"])

	heads = [k.box("corner", first | S(_mobile={"display": "none"}), [], custom={"role": "cell"})]
	for i, option in enumerate(options):
		name = k.text(f"head/{i}/name", option["name"], "item", "span", S(_mobile={"fontSize": "16px"}), colour=readable(k.tone["accent"], tint, k.tone["fg"]) if i == chosen else None)
		note = k.text(f"head/{i}/note", option.get("note"), "small", "span", S(fontVariantNumeric="tabular-nums"), colour=quiet(i))
		top = S(borderTopLeftRadius=k.design.radius, borderTopRightRadius=k.design.radius) if i == chosen else S()
		heads.append(k.box(f"head/{i}", cell | close(2) | S(justifyContent="flex-end") | shade(i) | top, [name, note], custom={"role": "columnheader"}, name=option["name"]))
	sticky = S(position="sticky", top="0px", zIndex="1", backgroundColor=k.tone["bg"])
	made = [k.box("head", line | sticky | rule("Bottom", k.tone["fg"]), heads, custom={"role": "row"}, name="Options")]
	for r, one in enumerate(sec["rows"]):
		label = k.box(f"{r}/label", first | close(2), [
			k.text(f"{r}/label/text", one["label"], "body", "span", S(fontWeight=k.design.strong)), k.text(f"{r}/label/note", one.get("note"), "small", "span", colour=quiet(-1)),
		], custom={"role": "rowheader"})  # fmt: skip
		cells = [label]
		for i, value in enumerate(one["values"]):
			look = cell | S(display="flex", alignItems="center") | shade(i)
			if isinstance(value, bool):
				mark = icon(k, f"{r}/{i}/mark", "check" if value else "minus", 22, k.tone["accent"] if value else quiet(i), "2.25" if value else "1.75")
				cells.append(k.box(f"{r}/{i}", look, [mark], custom={"role": "cell", "aria-label": "Yes" if value else "No"}))
			else:
				words = k.type("small") | S(fontVariantNumeric="tabular-nums", overflowWrap="break-word", fontWeight="600" if i == chosen else "400")
				cells.append(k.box(f"{r}/{i}", look, [k.node(f"{r}/{i}/text", "span", words, html=escape(value))], custom={"role": "cell"}))
		made.append(k.box(str(r), line | rule("Bottom", k.tone["line"]), cells, custom={"role": "row"}, name=one["label"]))
	custom = {"role": "table", "aria-label": sec.get("heading") or "Comparison"}
	return k.section([
		k.intro(sec), k.box("table", S(display="flex", flexDirection="column") | corners(k.design.radius), made, custom=custom),
		k.prose("note", sec.get("note"), "small", style=S(paddingTop="20px")),
	], label=None if sec.get("heading") else "Comparison")  # fmt: skip
