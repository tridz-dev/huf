"""Address, hours, phone and email."""

import re
from html import escape

from .._grid import columns_for, filled
from .._kit import Kit, S, Style, fr, rule
from .._slots import check_section, describe, href, many, text

KIND = "contact_facts"
ABOUT = (
	"Ways to reach the business. large: email and phone set very large. table: ruled rows beside a heading. "
	"offices: several addresses in columns, each with its own phone or email."
)
VARIANTS = ("large", "table", "offices")
OFFICE = {
	"name": text(50, required=True, about="city or branch"),
	"note": text(60, about="what this one is, like Head office"),
	"address": text(240, required=True, about="postal address, one line per row", multiline=True),
	"phone": text(40),
	"email": text(120),
	"map": href(),
}
FIELDS = {
	"heading": text(90),
	"lead": text(260),
	"email": text(120, about="email address"),
	"phone": text(40, about="phone number"),
	"address": text(240, about="postal address, one line per row", multiline=True),
	"map": href(),
	"hours": many({"days": text(40, required=True), "time": text(60, required=True)}, 1, 7, required=False),
	"offices": many(OFFICE, 2, 8, required=False),
}
SLOTS = describe(FIELDS)


def _check_ways(sec, path, ctx):
	if sec.get("email") and not re.match(r"^[^\s@]+@[^\s@]+\.[^\s@]+$", sec["email"]):
		ctx.error(f"{path}.email", "bad_email", f"'{sec['email']}' is not an email address.")
	if sec.get("phone") and not re.match(r"^\+?[\d\s().-]{5,}$", sec["phone"]):
		ctx.error(f"{path}.phone", "bad_phone", f"'{sec['phone']}' is not a phone number.")


def validate(raw, ctx):
	sec = check_section(raw, ctx, KIND, VARIANTS, FIELDS)
	several = sec["variant"] == "offices"
	if several != bool(raw.get("offices")):
		if several:
			ctx.error(f"{ctx.path}.offices", "missing_slot", f"offices needs the list: {FIELDS['offices'].spec}.")
		else:
			ctx.error(f"{ctx.path}.offices", "unused_slot", "a list of offices needs variant offices.", fix="Use variant offices.")
	for i, one in enumerate(sec.get("offices") or []):
		_check_ways(one, f"{ctx.path}.offices[{i}]", ctx)
	if not several and not any(sec.get(n) for n in ("email", "phone", "address", "hours")):
		ctx.error(
			ctx.path, "missing_slot", "contact_facts needs at least one of email, phone, address or hours."
		)
	_check_ways(sec, ctx.path, ctx)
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


def _offices(k, sec, tag):
	items = sec["offices"]
	grid, cells = filled(k, len(items), columns_for(len(items)), 2, 1)
	made = []
	for i, one in enumerate(items):
		lines = "<br>".join(escape(line.strip()) for line in one["address"].splitlines() if line.strip())
		ways = [k.quiet(f"{i}/{label.lower()}", {"label": value, "href": link}, step="small") for label, value, link in _ways(one)]
		if one.get("map"):
			ways.append(k.quiet(f"{i}/map", {"label": "Get directions", "href": one["map"]}, step="small"))
		made.append(k.box(str(i), k.stack("tight") | rule("Top", k.tone["fg"], "2px") | S(paddingTop="20px") | cells[i], [
			k.box(f"{i}/head", S(), [k.text(f"{i}/name", one["name"], "item", tag), k.text(f"{i}/note", one.get("note") or ("\u00a0" if any(o.get("note") for o in items) else None), "small", muted=True, style=S(_mobile={} if one.get("note") else {"display": "none"}))]),
			k.node(f"{i}/address", "address", k.type("body") | S(fontStyle="normal"), html=lines),
			k.box(f"{i}/ways", S(display="flex", flexDirection="column", alignItems="flex-start"), ways) if ways else None,
		], name=one["name"]))  # fmt: skip
	return k.section([k.intro(sec), k.box("list", grid, made)], label=None if sec.get("heading") else "Offices")


def compile(sec, ctx):
	k = Kit(sec, ctx)
	tag = "h3" if sec.get("heading") else "h2"
	if sec["variant"] == "offices":
		return _offices(k, sec, tag)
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
