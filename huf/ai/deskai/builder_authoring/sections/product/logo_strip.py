"""Names of customers, partners or certificates."""

from .._grid import columns_for, filled
from .._icons import icon, pick
from .._kit import Kit, S, corners, fr, rule
from .._slots import check_section, describe, image, many, text

KIND = "logo_strip"
ABOUT = (
	"Only names the user really gave. names: customers or partners as wordmarks in one line. credentials: certificates, registrations and "
	"memberships, each with what it covers."
)
VARIANTS = ("names", "credentials")
NAME = {"name": text(40, required=True), "note": text(90, about="credentials: what it covers, number or year"), "logo": image()}
FIELDS = {"heading": text(90, about="what the names have in common, like Used by"), "items": many(NAME, 2, 8)}
SLOTS = describe(FIELDS)
# weight, tracking, face: set words read as different companies without inventing a logo
SETTINGS = (("700", "-0.03em", "heading"), ("500", "0.02em", "body"), ("800", "-0.01em", "body"), ("600", "-0.045em", "heading"))


def validate(raw, ctx):
	return check_section(raw, ctx, KIND, VARIANTS, FIELDS)


def _mark(k, i, item):
	if item.get("logo"):
		look = S(height="28px", width="auto", maxWidth="150px", objectFit="contain", display="block")
		return k.node(f"{i}/logo", "img", look, attrs={"src": item["logo"]["src"], "alt": item["logo"]["alt"], "loading": "lazy"})
	weight, tracking, face = SETTINGS[i % len(SETTINGS)]
	look = S(fontFamily=k.design.font(face), fontSize="21px", fontWeight=weight, letterSpacing=tracking, lineHeight="1.2", whiteSpace="nowrap", _mobile={"fontSize": "18px"})
	return k.text(f"{i}/name", item["name"], "body", "span", look, muted=True)


def compile(sec, ctx):
	k = Kit(sec, ctx)
	items = sec["items"]
	reset = S(listStyleType="none", paddingLeft="0px", marginTop="0px", marginBottom="0px")
	if sec["variant"] == "names":
		head = k.text("heading", sec.get("heading"), "small", "p", muted=True, style=S(flexShrink="0", maxWidth="22ch"))
		made = [k.box(str(i), S(display="flex", alignItems="center"), [_mark(k, i, item)], element="li") for i, item in enumerate(items)]
		row = S(display="flex", flexWrap="wrap", alignItems="center", justifyContent="space-between", columnGap="36px", rowGap="18px", flexGrow="1")
		phone = {"justifyContent": "flex-start", "columnGap": "28px", "rowGap": "14px"}
		look = S(display="flex", alignItems="center", columnGap="56px", rowGap="18px", _tablet={"flexDirection": "column", "alignItems": "stretch"})
		half = {"paddingTop": "36px", "paddingBottom": "36px"}
		return k.section([k.box("line", look, [head, k.box("list", row | reset | S(_mobile=phone), made, element="ul")])],
			style=S(_tablet=half, _mobile={"paddingTop": "28px", "paddingBottom": "28px"}, **half), label=sec.get("heading") or "Names")  # fmt: skip
	used, made = set(), []
	grid, cells = filled(k, len(items), columns_for(len(items)), 2, 1)
	for i, item in enumerate(items):
		badge = S(display="flex", alignItems="center", justifyContent="center", width="44px", height="44px", flexShrink="0") | corners(k.design.radius)
		on = k.on("paper" if k.tone_name == "surface" else "surface" if k.tone_name == "paper" else k.tone_name)
		mark = k.box(f"{i}/badge", badge | S(backgroundColor=on.tone["bg"]), [icon(k, f"{i}/icon", pick(item["name"], item.get("note"), used=used, plain=False) or "award", 22)])
		if item.get("logo"):
			mark = _mark(k, i, item)
		say = k.box(f"{i}/say", k.stack("tight") | S(rowGap="2px"), [k.text(f"{i}/name", item["name"], "body", "span", S(fontWeight=k.design.strong)), k.text(f"{i}/note", item.get("note"), "small", "span", muted=True)])
		made.append(k.box(str(i), S(display="flex", columnGap="16px", alignItems="center") | cells[i], [mark, say], element="li"))
	if not sec.get("heading"):
		return k.section([k.box("list", grid | reset, made, element="ul")], label="Credentials")
	head = k.heading("heading", sec["heading"], "subheading", width=300, lines=3)
	if len(items) > 4:
		return k.section([k.box("intro", k.gap("gap", "paddingBottom"), [head]), k.box("list", grid | reset | rule("Top", k.tone["line"]) | k.gap("gap", "paddingTop"), made, element="ul")])
	grid, cells = filled(k, len(items), 2 if len(items) > 1 else 1, 2, 1)
	for block, cell in zip(made, cells, strict=True):
		block["baseStyles"] |= cell.base
	return k.section([k.box("split", k.grid(fr(4, 8), fr(1)), [head, k.box("list", grid | reset, made, element="ul")])])
