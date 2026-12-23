"""Address, hours, phone and email."""

import re
from html import escape

from .._kit import Kit, S, Style, fr, rule
from .._slots import check_section, describe, href, many, text

KIND = "contact_facts"
ABOUT = (
	"Ways to reach the business. large: email and phone set very large. table: ruled rows beside a heading."
)
VARIANTS = ("large", "table")
FIELDS = {
	"heading": text(90),
	"lead": text(260),
	"email": text(120, about="email address"),
	"phone": text(40, about="phone number"),
	"address": text(240, about="postal address, one line per row", multiline=True),
	"map": href(),
	"hours": many({"days": text(40, required=True), "time": text(60, required=True)}, 1, 7, required=False),
}
SLOTS = describe(FIELDS)


def validate(raw, ctx):
	sec = check_section(raw, ctx, KIND, VARIANTS, FIELDS)
	if not any(sec.get(n) for n in ("email", "phone", "address", "hours")):
		ctx.error(
			ctx.path, "missing_slot", "contact_facts needs at least one of email, phone, address or hours."
		)
	if sec.get("email") and not re.match(r"^[^\s@]+@[^\s@]+\.[^\s@]+$", sec["email"]):
		ctx.error(f"{ctx.path}.email", "bad_email", f"'{sec['email']}' is not an email address.")
	if sec.get("phone") and not re.match(r"^\+?[\d\s().-]{5,}$", sec["phone"]):
		ctx.error(f"{ctx.path}.phone", "bad_phone", f"'{sec['phone']}' is not a phone number.")
	return sec


def _ways(sec):
	ways = []
	if sec.get("email"):
		ways.append(("Email", sec["email"], f"mailto:{sec['email']}"))
	if sec.get("phone"):
		ways.append(("Phone", sec["phone"], "tel:" + re.sub(r"[^\d+]", "", sec["phone"])))
	return ways


def _address(k, sec):
	if not sec.get("address"):
		return None
	lines = "<br>".join(escape(line.strip()) for line in sec["address"].splitlines() if line.strip())
	street = k.node("address/text", "p", k.type("body"), html=lines)
	directions = (
		k.quiet("address/map", {"label": "Get directions", "href": sec["map"]}) if sec.get("map") else None
	)
	return k.box("address", S(fontStyle="normal"), [street, directions], element="address")


def _hours(k, sec):
	rows = []
	for i, row in enumerate(sec.get("hours") or []):
		pair = [
			k.box(
				f"hours/{i}/dt", S(), [k.text(f"hours/{i}/days", row["days"], "body", "span")], element="dt"
			),
			k.box(
				f"hours/{i}/dd",
				S(marginLeft="0px"),
				[k.text(f"hours/{i}/time", row["time"], "body", "span", muted=True)],
				element="dd",
			),
		]
		rows.append(
			k.box(
				f"hours/{i}",
				S(display="flex", justifyContent="space-between", columnGap="24px", paddingBottom="6px"),
				pair,
			)
		)
	return (
		k.box("hours", S(marginTop="0px", marginBottom="0px", maxWidth="420px"), rows, element="dl")
		if rows
		else None
	)


def compile(sec, ctx):
	k = Kit(sec, ctx)
	tag = "h3" if sec.get("heading") else "h2"
	blocks = [("Address", _address(k, sec)), ("Hours", _hours(k, sec))]
	if sec["variant"] == "table":
		rows = []
		content = [
			(label, k.quiet(label.lower(), {"label": value, "href": link}, S(marginTop="-9px")))
			for label, value, link in _ways(sec)
		]
		for label, body in [*content, *blocks]:
			if body:
				row = (
					k.grid(fr(3, 9))
					| rule("Top", k.tone["line"])
					| S(paddingTop="22px", paddingBottom="18px", _mobile={"rowGap": "10px"})
				)
				rows.append(
					k.box(
						f"row/{label}",
						row,
						[k.text(f"row/{label}/label", label, "body", tag, muted=True), body],
					)
				)
		return k.section([k.aside(sec, k.box("list", rule("Bottom", k.tone["line"]), rows))])
	big = []
	for label, value, link in _ways(sec):
		look = k.display(k.design.fit(value, "title", 1180, 1)) | S(
			display="inline-block", overflowWrap="anywhere", minHeight="44px", textDecorationLine="underline",
			textDecorationThickness="0.045em", textUnderlineOffset="0.14em", textDecorationColor=k.tone["line"],
		) | Style({"hover:color": k.tone["accent"], "hover:textDecorationColor": k.tone["accent"]}) | k.focus()  # fmt: skip
		title = k.text(f"{label}/label", label, "small", tag, muted=True)
		big.append(
			k.box(
				label,
				k.stack("tight") | S(rowGap="4px", alignItems="flex-start"),
				[title, k.node(label.lower(), "a", look, html=escape(value), attrs={"href": link})],
			)
		)
	small = [
		k.box(f"{label}/box", k.stack("tight"), [k.text(f"{label}/label", label, "small", tag, muted=True), body])
		for label, body in blocks if body
	]  # fmt: skip
	line = rule("Top", k.tone["line"]) | k.gap("gap", "paddingTop") if big else S()
	foot = k.box("more", k.grid(fr(*[1] * max(len(small), 2)), fr(1, 1)) | line, small) if small else None
	return k.section(
		[
			k.intro(sec),
			k.box("list", k.stack("block"), [k.box("ways", k.stack("gap"), big) if big else None, foot]),
		]
	)
