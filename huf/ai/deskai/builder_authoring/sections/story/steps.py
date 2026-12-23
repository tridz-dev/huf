"""A process in order."""

from html import escape

from .._grid import close
from .._kit import Kit, S, corners, fr, rule
from .._slots import check_section, describe, many, text

KIND = "steps"
ABOUT = (
	"A process in order. rail: across the page, up to four steps. stack: down the page beside a held heading. "
	"path: numbers joined by a line, up to five steps."
)
VARIANTS = ("rail", "stack", "path")
ITEM = {"title": text(70, required=True), "body": text(240, required=True)}
FIELDS = {"heading": text(90), "lead": text(260), "items": many(ITEM, 2, 6)}
SLOTS = describe(FIELDS)


def validate(raw, ctx):
	sec = check_section(raw, ctx, KIND, VARIANTS, FIELDS)
	if sec["variant"] == "rail" and len(sec.get("items") or []) > 4:
		ctx.error(
			f"{ctx.path}.items", "bad_count", "rail takes 2 to 4 steps.", fix="Use variant stack for more."
		)
	if sec["variant"] == "path" and len(sec.get("items") or []) > 5:
		ctx.error(f"{ctx.path}.items", "bad_count", "path takes 2 to 5 steps.", fix="Use variant stack for more.")
	return sec


def _numeral(k, path, i, sizes):
	look = k.display(sizes, k.tone["accent"]) | S(lineHeight="1")
	return k.node(path, "span", look, html=escape(str(i + 1)), custom={"aria-hidden": "true"})


LIST = {"listStyleType": "none", "paddingLeft": "0px", "marginTop": "0px", "marginBottom": "0px"}


def _path(k, sec, tag):
	"""Numbers on one line: across on a wide screen, down the side elsewhere."""
	made = []
	count = len(sec["items"])
	for i, item in enumerate(sec["items"]):
		dot = k.type("small", colour=k.tone["on_button"]) | S(
			display="flex", alignItems="center", justifyContent="center", width="40px", height="40px", flexShrink="0", lineHeight="1", fontWeight="700",
			backgroundColor=k.tone["button"], position="relative", zIndex="1",
		) | corners("0px" if k.design.radius == "0px" else "999px")  # fmt: skip
		number = k.node(f"{i}/no", "span", dot, html=str(i + 1), custom={"aria-hidden": "true"})
		down = {"top": "20px", "bottom": "-20px", "left": "19px", "right": "auto", "width": "2px", "height": "auto"}
		line = S(position="absolute", top="19px", left="40px", right="0px", height="2px", backgroundColor=k.tone["line"], _tablet=down, _mobile=down)
		say = k.box(f"{i}/say", close(6) | S(paddingRight="28px", _tablet={"paddingRight": "0px", "paddingTop": "6px"}), [
			k.text(f"{i}/title", item["title"], "item", tag), k.prose(f"{i}/body", item["body"], measure="46ch"),
		])  # fmt: skip
		side = {"flexDirection": "row", "columnGap": "20px", "paddingBottom": "32px" if i < count - 1 else "0px"}
		look = S(position="relative", display="flex", flexDirection="column", rowGap="24px", minWidth="0px", _tablet=side)
		made.append(k.box(str(i), look, [k.box(f"{i}/line", line) if i < count - 1 else None, number, say], element="li", name=item["title"]))
	grid = k.grid(fr(*[1] * count), fr(1)) | S(rowGap="0px", columnGap="0px", _tablet={"rowGap": "0px"}, _mobile={"rowGap": "0px"})
	return k.box("list", grid | S(**LIST), made, element="ol")


def compile(sec, ctx):
	k = Kit(sec, ctx)
	tag = "h3" if sec.get("heading") else "h2"
	if sec["variant"] == "path":
		return k.section([k.intro(sec), _path(k, sec, tag)])
	rows = []
	rail = sec["variant"] == "rail"
	for i, item in enumerate(sec["items"]):
		title = k.text(f"{i}/title", item["title"], "item", tag)
		body = k.prose(f"{i}/body", item["body"], measure="46ch")
		say = k.box(f"{i}/say", k.stack("tight") | S(rowGap="6px"), [title, body])
		if rail:
			look = k.stack("gap") | rule("Top", k.tone["fg"], "2px") | S(paddingTop="20px")
			look = look | S(_mobile={"display": "grid", "gridTemplateColumns": "48px minmax(0, 1fr)"})
			rows.append(k.box(str(i), look, [_numeral(k, f"{i}/no", i, (72, 60, 40)), say], element="li"))
		else:
			look = S(
				display="grid",
				gridTemplateColumns="96px minmax(0, 1fr)",
				_mobile={"gridTemplateColumns": "48px minmax(0, 1fr)"},
			)
			line = S() if i == 0 else rule("Top", k.tone["line"]) | k.gap("row", "paddingTop")
			rows.append(
				k.box(
					str(i),
					look | line | k.gap("row", "paddingBottom"),
					[_numeral(k, f"{i}/no", i, (52, 48, 40)), say],
					element="li",
				)
			)
	if rail:
		n = len(rows)
		grid = k.grid(fr(*[1] * n), fr(*[1] * n) if n < 4 else fr(1, 1))
		return k.section([k.intro(sec), k.box("list", grid | S(**LIST), rows, element="ol")])
	return k.section(
		[k.aside(sec, k.box("list", S(display="flex", flexDirection="column", **LIST), rows, element="ol"))]
	)
