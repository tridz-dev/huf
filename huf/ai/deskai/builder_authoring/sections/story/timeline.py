"""Dated events in order."""

from html import escape

from .._kit import Kit, S, fr, rule
from .._slots import check_section, describe, many, text

KIND = "timeline"
ABOUT = "Dated events in order. ledger: large dates down the left. across: up to five events in one row."
VARIANTS = ("ledger", "across")
ITEM = {"date": text(30, required=True), "title": text(90, required=True), "body": text(280)}
FIELDS = {"heading": text(90), "lead": text(260), "items": many(ITEM, 2, 12)}
SLOTS = describe(FIELDS)
LIST = {"listStyleType": "none", "paddingLeft": "0px", "marginTop": "0px", "marginBottom": "0px"}


def validate(raw, ctx):
	sec = check_section(raw, ctx, KIND, VARIANTS, FIELDS)
	if sec["variant"] == "across" and len(sec.get("items") or []) > 5:
		ctx.error(
			f"{ctx.path}.items",
			"bad_count",
			"across takes 2 to 5 events.",
			fix="Use variant ledger for more.",
		)
	return sec


def compile(sec, ctx):
	k = Kit(sec, ctx)
	tag = "h3" if sec.get("heading") else "h2"
	across = sec["variant"] == "across"
	made = []
	for i, item in enumerate(sec["items"]):
		size = k.design.fit(item["date"], "subheading" if across else "heading", 220 if across else 380, 1)
		date = k.node(f"{i}/date", "span", k.display(size, k.tone["accent"]), html=escape(item["date"]))
		say = k.box(
			f"{i}/say",
			k.stack("tight") | S(rowGap="6px"),
			[k.text(f"{i}/title", item["title"], "item", tag), k.prose(f"{i}/body", item.get("body"))],
		)
		if across:
			made.append(
				k.box(
					str(i),
					k.stack("stack") | rule("Top", k.tone["fg"], "2px") | S(paddingTop="18px"),
					[date, say],
					element="li",
				)
			)
			continue
		row = (
			k.grid(fr(5, 7), fr(4, 8))
			| rule("Top", k.tone["line"])
			| k.gap("row", "paddingTop", "paddingBottom")
		)
		made.append(
			k.box(
				str(i), row | S(alignItems="baseline", _mobile={"rowGap": "8px"}), [date, say], element="li"
			)
		)
	look = (
		k.grid(fr(*[1] * len(made)), fr(1, 1))
		if across
		else S(display="flex", flexDirection="column") | rule("Bottom", k.tone["line"])
	)
	return k.section([k.intro(sec), k.box("list", look | S(**LIST), made, element="ol")])
