"""A process in order."""

from html import escape

from .._kit import Kit, S, fr, rule
from .._slots import check_section, describe, many, text

KIND = "steps"
ABOUT = (
	"A process in order. rail: across the page, up to four steps. stack: down the page beside a held heading."
)
VARIANTS = ("rail", "stack")
ITEM = {"title": text(70, required=True), "body": text(240, required=True)}
FIELDS = {"heading": text(90), "lead": text(260), "items": many(ITEM, 2, 6)}
SLOTS = describe(FIELDS)


def validate(raw, ctx):
	sec = check_section(raw, ctx, KIND, VARIANTS, FIELDS)
	if sec["variant"] == "rail" and len(sec.get("items") or []) > 4:
		ctx.error(
			f"{ctx.path}.items", "bad_count", "rail takes 2 to 4 steps.", fix="Use variant stack for more."
		)
	return sec


def _numeral(k, path, i, sizes):
	look = k.display(sizes, k.tone["accent"]) | S(lineHeight="1")
	return k.node(path, "span", look, html=escape(str(i + 1)), custom={"aria-hidden": "true"})


LIST = {"listStyleType": "none", "paddingLeft": "0px", "marginTop": "0px", "marginBottom": "0px"}


def compile(sec, ctx):
	k = Kit(sec, ctx)
	tag = "h3" if sec.get("heading") else "h2"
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
