"""Prices as given by the business."""

from html import escape

from .._kit import Kit, S, fr, rule
from .._slots import check_section, describe, flag, link, many, text
from ..family import lists

KIND = "pricing"
ABOUT = (
	"Price plans. columns: joined columns with one filled. ledger: ruled rows, good for services and rates."
)
VARIANTS = ("columns", "ledger")
TIER = {
	"name": text(40, required=True),
	"price": text(24, required=True, about="as it should read, with currency"),
	"period": text(40, about="per month, per guest"),
	"summary": text(160),
	"includes": many(text(90), 1, 10, required=False),
	"action": link(),
	"featured": flag("fill this plan; at most one"),
}
FIELDS = {
	"heading": text(90),
	"lead": text(260),
	"tiers": many(TIER, 1, 8),
	"note": text(200, about="tax, billing or validity"),
}
SLOTS = describe(FIELDS)


def validate(raw, ctx):
	sec = check_section(raw, ctx, KIND, VARIANTS, FIELDS)
	tiers = sec.get("tiers") or []
	if sum(1 for t in tiers if t.get("featured")) > 1:
		ctx.error(f"{ctx.path}.tiers", "bad_count", "only one plan can be featured.")
	if sec["variant"] == "columns" and not 2 <= len(tiers) <= 4:
		ctx.error(f"{ctx.path}.tiers", "bad_count", "columns takes 2 to 4 plans.", fix="Use variant ledger.")
	return sec


def _price(k, i, tier, step, width):
	amount = k.node(
		f"{i}/price",
		"span",
		k.display(k.design.fit(tier["price"], step, width, 1)) | S(lineHeight="1"),
		html=escape(tier["price"]),
	)
	period = k.text(f"{i}/period", tier.get("period"), "small", "span", muted=True)
	return k.box(
		f"{i}/amount",
		S(display="flex", flexWrap="wrap", alignItems="baseline", columnGap="10px", rowGap="4px"),
		[amount, period],
	)


def _includes(k, i, tier, style=None):
	rows = [
		k.node(
			f"{i}/in/{j}",
			"li",
			k.type("small") | (rule("Top", k.tone["line"]) | S(paddingTop="11px", paddingBottom="11px")),
			html=escape(entry),
		)
		for j, entry in enumerate(tier.get("includes") or [])
	]
	reset = S(listStyleType="none", paddingLeft="0px", marginTop="0px", marginBottom="0px")
	return k.box(f"{i}/in", reset | style, rows, element="ul") if rows else None


def _columns(k, sec, tag):
	made = []
	count = len(sec["tiers"])
	for i, tier in enumerate(sec["tiers"]):
		on = k.on("ink" if k.tone_name != "ink" else "paper") if tier.get("featured") else k
		side = "26px" if count == 4 else "32px"
		look = on.stack("gap") | S(
			boxSizing="border-box", backgroundColor=on.tone["bg"], color=on.tone["fg"], paddingTop="32px", paddingBottom="36px",
			paddingLeft=side, paddingRight=side, _mobile={"paddingLeft": "22px", "paddingRight": "22px"},
		)  # fmt: skip
		if not tier.get("featured"):
			look = look | rule("Top", k.tone["fg"], "2px")
		else:
			look = look | rule("Top", on.tone["bg"], "2px")
		action = tier.get("action")
		act = (
			on.button(f"{i}/action", action, S(width="100%"))
			if tier.get("featured")
			else on.quiet(f"{i}/action", action)
		)
		head = on.box(f"{i}/head", on.stack("tight"), [
			on.text(f"{i}/name", tier["name"], "item", tag), _price(on, i, tier, "heading", 270), on.prose(f"{i}/summary", tier.get("summary"), "small"),
		])  # fmt: skip
		made.append(on.box(str(i), look, [head, _includes(on, i, tier, S(flexGrow="1")), act]))
	return k.box(
		"tiers",
		k.grid(fr(*[1] * count), fr(1, 1) if count != 3 else fr(1, 1, 1))
		| S(columnGap="0px", _tablet={"columnGap": "0px", "rowGap": "0px"}, _mobile={"rowGap": "20px"}),
		made,
	)


def _ledger(k, sec, tag):
	rows = []
	for i, tier in enumerate(sec["tiers"]):
		say = k.box(
			f"{i}/say",
			k.stack("tight"),
			[
				k.prose(f"{i}/summary", tier.get("summary")),
				_includes(k, i, tier),
				k.quiet(f"{i}/action", tier.get("action")),
			],
		)
		row = (
			k.grid(fr(4, 5, 3), fr(4, 6))
			| rule("Top", k.tone["line"])
			| k.gap("row", "paddingTop", "paddingBottom")
		)
		name = k.heading(f"{i}/name", tier["name"], "subheading", tag, width=380, lines=2)
		price = _price(k, i, tier, "subheading", 260)
		price["baseStyles"] |= {"justifyContent": "flex-end"}
		price["tabletStyles"] |= {"justifyContent": "flex-start", "gridColumnStart": "2"}
		price["mobileStyles"] |= {"gridColumnStart": "auto"}
		rows.append(k.box(str(i), row | S(_mobile={"rowGap": "10px"}), [name, say, price]))
	return k.box("tiers", S(display="flex", flexDirection="column") | rule("Bottom", k.tone["line"]), rows)


def compile(sec, ctx):
	k = Kit(sec, ctx)
	tag = "h3" if sec.get("heading") else "h2"
	if k.family and sec["variant"] == "ledger":
		plans = lists.prices(k, sec, tag, _includes)
		note = k.prose("note", sec.get("note"), "small", style=S(paddingTop="20px"))
		return k.section([k.aside(sec, k.box("sheet", S(minWidth="0px"), [plans, note]))])
	plans = (_columns if sec["variant"] == "columns" else _ledger)(k, sec, tag)
	return k.section(
		[k.intro(sec), plans, k.prose("note", sec.get("note"), "small", style=S(paddingTop="28px"))]
	)
