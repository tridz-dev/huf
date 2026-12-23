"""What a company does, as an index a visitor can scan."""

from .._icons import icon
from .._kit import Kit, S, Style, fr, rule
from .._slots import check_section, describe, href, link, many, text

KIND = "service_list"
ABOUT = (
	"Services of a company or group. index: one wide row per service with what it covers and an arrow to its page. "
	"areas: each practice or division beside the services in it, for 8 or more services."
)
VARIANTS = ("index", "areas")
SERVICE = {
	"title": text(60, required=True),
	"body": text(240),
	"covers": many(text(60), 1, 10, required=False),
	"href": href(),
}
FIELDS = {"heading": text(90), "lead": text(260), "items": many(SERVICE, 2, 10), "action": link()}
SLOTS = describe(FIELDS)


def validate(raw, ctx):
	sec = check_section(raw, ctx, KIND, VARIANTS, FIELDS)
	for i, item in enumerate(sec.get("items") or []):
		if sec["variant"] == "areas" and not item.get("covers"):
			ctx.error(f"{ctx.path}.items[{i}].covers", "missing_slot", "areas lists the services of every area.", fix="Add covers or use variant index.")
	return sec


def _title(k, i, item, tag, width):
	return k.heading(f"{i}/title", item["title"], "subheading", tag, width=width, lines=2)


def _index(k, sec, tag):
	rows = []
	for i, item in enumerate(sec["items"]):
		covers = k.text(f"{i}/covers", " \u00b7 ".join(item.get("covers") or []), "small", colour=k.tone["fg"], style=S(fontWeight="500"))
		say = k.box(f"{i}/say", k.stack("tight"), [k.prose(f"{i}/body", item.get("body"), measure="56ch"), covers])
		arrow = icon(k, f"{i}/arrow", "arrow", 26, k.tone["accent"], style=S(justifySelf="end", marginTop="4px", _mobile={"display": "none"})) if item.get("href") else None
		look = (
			S(**{"display": "grid", "gridTemplateColumns": f"{fr(5, 6)} 40px", "alignItems": "start"}, _tablet={"gridTemplateColumns": f"{fr(5, 6)} 32px"}, _mobile={"gridTemplateColumns": fr(1), "rowGap": "10px"})
			| k.gap("gap", "columnGap") | rule("Top", k.tone["line"]) | k.gap("row", "paddingTop", "paddingBottom")
		)  # fmt: skip
		inside = [_title(k, i, item, tag, 440), say, arrow]
		if not item.get("href"):
			rows.append(k.box(str(i), look, inside, name=item["title"]))
			continue
		link_look = S(color=k.tone["fg"], textDecorationLine="none", transitionProperty="color, border-color", transitionDuration="160ms")
		hover = Style({"hover:color": k.tone["accent"], "hover:borderTopColor": k.tone["accent"]})
		inside[0]["baseStyles"]["color"] = "inherit"
		rows.append(k.node(str(i), "a", look | link_look | hover | k.focus(), inside, attrs={"href": item["href"]}, name=item["title"]))
	return rows


def _areas(k, sec, tag):
	rows = []
	for i, item in enumerate(sec["items"]):
		more = k.quiet(f"{i}/more", {"label": item["title"], "href": item["href"]}, step="subheading") if item.get("href") else None
		head = k.box(f"{i}/head", k.stack("tight"), [
			k.box(f"{i}/title/wrap", S(), [more], element=tag) if more else _title(k, i, item, tag, 360), k.prose(f"{i}/body", item.get("body"), measure="38ch"),
		])  # fmt: skip
		covers = [
			k.text(f"{i}/covers/{j}", value, "body", "li", rule("Bottom", k.tone["line"]) | S(paddingTop="11px", paddingBottom="11px"))
			for j, value in enumerate(item["covers"])
		]
		reset = S(listStyleType="none", paddingLeft="0px", marginTop="-11px", marginBottom="0px")
		pair = fr(1, 1) if len(covers) > 3 else fr(1)
		listed = k.box(f"{i}/covers", k.grid(pair, pair, fr(1)) | S(rowGap="0px", alignContent="start", _tablet={"rowGap": "0px"}, _mobile={"rowGap": "0px"}) | reset, covers, element="ul")
		look = k.grid(fr(4, 8), fr(4, 8)) | rule("Top", k.tone["fg"]) | k.gap("gap", "paddingTop", "paddingBottom")
		rows.append(k.box(str(i), look, [head, listed], name=item["title"]))
	return rows


def compile(sec, ctx):
	k = Kit(sec, ctx)
	tag = "h3" if sec.get("heading") else "h2"
	index = sec["variant"] == "index"
	rows = (_index if index else _areas)(k, sec, tag)
	look = S(display="flex", flexDirection="column") | (rule("Bottom", k.tone["line"]) if index else S())
	return k.section([k.intro(sec), k.box("list", look, rows), k.quiet("action", sec.get("action"), S(marginTop="20px"))])
