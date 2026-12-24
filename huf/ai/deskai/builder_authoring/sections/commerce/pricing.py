"""Prices as given by the business."""

from html import escape

from .._icons import icon
from .._kit import Kit, S, Style, corners, fr, rule
from .._slots import check_section, describe, flag, link, many, text
from ..family import lists

KIND = "pricing"
ABOUT = (
	"Price plans. columns: 2-4 plans side by side, one filled, with what each includes ticked. ledger: ruled rows with the price on the right, "
	"good for services and rates."
)
VARIANTS = ("columns", "ledger")
TIER = {
	"name": text(40, required=True),
	"price": text(24, required=True, about="as it should read, with currency"),
	"period": text(40, about="per month, per guest"),
	"yearly": text(60, about="the other way to pay, like €24 per month when billed yearly"),
	"summary": text(160),
	"label": text(24, about="short word above one plan, like For most teams"),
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
		k.display(k.design.fit(tier["price"], step, width, 1)) | S(lineHeight="1", fontVariantNumeric="tabular-nums", fontWeight=max(k.design.weight, "600")),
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
		k.box(f"{i}/in/{j}", S(display="flex", columnGap="10px", alignItems="flex-start"), [
			icon(k, f"{i}/in/{j}/tick", "check", 18, stroke="2.25", style=S(marginTop="2px")), k.text(f"{i}/in/{j}/text", entry, "small", "span"),
		], element="li")
		for j, entry in enumerate(tier.get("includes") or [])
	]  # fmt: skip
	reset = S(display="flex", flexDirection="column", rowGap="11px", listStyleType="none", paddingLeft="0px", marginTop="0px", marginBottom="0px")
	return k.box(f"{i}/in", reset | style, rows, element="ul") if rows else None


def _outline(k, path, action, style=None):
	"""The button of a plan that is not the featured one: same size, no fill."""
	made = k.button(path, action, style)
	if made:
		edge = {f"border{side}{part}": value for side in ("Top", "Right", "Bottom", "Left") for part, value in (("Width", "1px"), ("Style", "solid"), ("Color", k.tone["fg"]))}
		made["baseStyles"] |= {"backgroundColor": k.tone["bg"], "color": k.tone["fg"], **edge}
	return made


def _columns(k, sec, tag):
	made = []
	count = len(sec["tiers"])
	named = any(tier.get("label") for tier in sec["tiers"])
	for i, tier in enumerate(sec["tiers"]):
		chosen = bool(tier.get("featured"))
		on = k.on("ink" if k.tone_name != "ink" else "paper") if chosen else k
		side = {"paddingLeft": "26px" if count == 4 else "32px", "paddingRight": "26px" if count == 4 else "32px"}
		look = on.stack("gap") | Style({**side, "boxSizing": "border-box", "backgroundColor": on.tone["bg"], "color": on.tone["fg"], "paddingTop": "32px", "paddingBottom": "36px"}, None, {"paddingLeft": "22px", "paddingRight": "22px"})
		for edge in ("Top", "Right", "Bottom", "Left"):
			look = look | rule(edge, on.tone["bg"] if chosen else k.tone["line"])
		look = look | corners(k.design.radius)
		# plans of equal rows line up: label, name, price and button sit at the same height
		label = on.text(f"{i}/label", tier.get("label") or ("\u00a0" if named else None), "small", colour=on.tone["accent"], style=S(fontWeight="600", _mobile={} if tier.get("label") else {"display": "none"}))
		head = on.box(f"{i}/head", on.stack("tight"), [label, on.text(f"{i}/name", tier["name"], "item", tag), _price(on, i, tier, "heading", 250), on.text(f"{i}/yearly", tier.get("yearly"), "small", muted=True), on.prose(f"{i}/summary", tier.get("summary"), "small", style=S(paddingTop="4px"))])
		act = (on.button if chosen else lambda *a: _outline(on, *a))(f"{i}/action", tier.get("action"), S(width="100%"))
		foot = on.box(f"{i}/foot", on.stack("gap"), [act, _includes(on, i, tier, S(paddingTop="4px"))])
		made.append(on.box(str(i), look | S(justifyContent="flex-start"), [head, foot], name=tier["name"]))
	tablet = fr(1, 1) if count != 3 else fr(1)
	grid = k.grid(fr(*[1] * count), tablet) | S(columnGap="16px", rowGap="16px", _tablet={"columnGap": "16px", "rowGap": "16px"}, _mobile={"rowGap": "16px"})
	return k.box("tiers", grid, made)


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
				k.text(f"{i}/yearly", tier.get("yearly"), "small", muted=True),
			],
		)
		row = (
			k.grid(fr(4, 5, 3), fr(4, 6))
			| rule("Top", k.tone["line"])
			| k.gap("row", "paddingTop", "paddingBottom")
		)
		name = k.heading(f"{i}/name", tier["name"], "subheading", tag, width=380, lines=2)
		price = _price(k, i, tier, "subheading", 260)
		price["baseStyles"] |= {"justifyContent": "flex-end", "textAlign": "right"}
		price["tabletStyles"] |= {"justifyContent": "flex-end", "gridColumnStart": "2", "gridRowStart": "1"}
		price["mobileStyles"] |= {"gridColumnStart": "auto", "gridRowStart": "auto", "justifyContent": "flex-start", "textAlign": "left"}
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
