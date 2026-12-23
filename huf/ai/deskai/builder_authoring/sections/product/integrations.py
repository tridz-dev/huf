"""Other tools the product works with."""

from .._grid import columns_for, filled
from .._icons import icon, icon_slot
from .._kit import Kit, S, corners, fr, rule
from .._screen import border, initials
from .._slots import check_section, describe, href, link, many, text

KIND = "integrations"
ABOUT = "Tools it connects to, only ones the user named. grid: tiles with what passes between the two. list: names grouped by purpose, for many."
VARIANTS = ("grid", "list")
TOOL = {"name": text(30, required=True), "note": text(80, about="what passes between the two"), "icon": icon_slot(), "href": href()}
GROUP = {"title": text(40, required=True), "names": many(text(30), 1, 12)}
FIELDS = {
	"heading": text(90),
	"lead": text(260),
	"items": many(TOOL, 3, 12, required=False),
	"groups": many(GROUP, 2, 6, required=False),
	"action": link(),
}
SLOTS = describe(FIELDS)


def validate(raw, ctx):
	sec = check_section(raw, ctx, KIND, VARIANTS, FIELDS)
	need, other = ("items", "groups") if sec["variant"] == "grid" else ("groups", "items")
	if not raw.get(need):
		ctx.error(f"{ctx.path}.{need}", "missing_slot", f"{sec['variant']} needs {need}: {FIELDS[need].spec}.")
	elif raw.get(other):
		ctx.error(f"{ctx.path}.{other}", "unused_slot", f"{other} is only shown by the other variant.", fix=f"Remove {other}.")
	return sec


def _tile(k, i, tool, cell):
	mark = S(
		display="flex", alignItems="center", justifyContent="center", width="40px", height="40px", flexShrink="0", backgroundColor=k.tone["bg"],
		color=k.tone["accent"],
	) | corners("0px" if k.design.radius == "0px" else "9px") | border(k)  # fmt: skip
	if tool.get("icon"):
		sign = k.box(f"{i}/mark", mark, [icon(k, f"{i}/icon", tool["icon"], 20)])
	else:
		word = k.type("small", colour=k.tone["accent"]) | S(fontWeight="700", lineHeight="1")
		sign = k.box(f"{i}/mark", mark, [k.node(f"{i}/letters", "span", word, html=initials(tool["name"])[:2], custom={"aria-hidden": "true"})])
	name = {"label": tool["name"], "href": tool.get("href")}
	title = k.quiet(f"{i}/name", name, S(minHeight="44px", marginTop="-10px", marginBottom="-10px")) if tool.get("href") else k.text(f"{i}/name", tool["name"], "body", "span", S(fontWeight=k.design.strong))
	say = k.box(f"{i}/say", k.stack("tight") | S(rowGap="2px"), [title, k.text(f"{i}/note", tool.get("note"), "small", "span", muted=True)])
	look = S(display="flex", columnGap="14px", alignItems="center" if not tool.get("note") else "flex-start", paddingTop="18px", paddingBottom="18px") | rule("Top", k.tone["line"])
	return k.box(str(i), look | cell, [sign, say], element="li")


def compile(sec, ctx):
	k = Kit(sec, ctx)
	reset = S(listStyleType="none", paddingLeft="0px", marginTop="0px", marginBottom="0px")
	if sec["variant"] == "grid":
		items = sec["items"]
		beside = bool(sec.get("heading")) and len(items) <= 8
		grid, cells = filled(k, len(items), 2 if beside else columns_for(len(items)), 2, 1)
		tiles = [_tile(k, i, tool, cells[i]) for i, tool in enumerate(items)]
		listed = k.box("list", grid | S(rowGap="0px", _tablet={"rowGap": "0px"}, _mobile={"rowGap": "0px"}) | reset, tiles, element="ul")
		more = k.quiet("action", sec.get("action"))
		if beside:
			return k.section([k.aside(sec, listed, extra=[more])])
		return k.section([k.intro(sec), listed, more])
	tag = "h3" if sec.get("heading") else "h2"
	rows = []
	for i, group in enumerate(sec["groups"]):
		names = [k.text(f"{i}/{j}", name, "body", "li", S(fontWeight=k.design.strong)) for j, name in enumerate(group["names"])]
		line = k.grid(fr(3, 9)) | rule("Top", k.tone["line"]) | k.gap("row", "paddingTop", "paddingBottom") | S(_mobile={"rowGap": "8px"})
		wrap = S(display="flex", flexWrap="wrap", columnGap="28px", rowGap="8px") | reset
		rows.append(k.box(str(i), line, [k.text(f"{i}/title", group["title"], "body", tag, muted=True), k.box(f"{i}/names", wrap, names, element="ul")]))
	return k.section([k.intro(sec), k.box("list", rule("Bottom", k.tone["line"]), rows), k.quiet("action", sec.get("action"), S(marginTop="20px"))])
