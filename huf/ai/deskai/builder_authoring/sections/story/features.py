"""What the thing does, without three equal icon cards."""

from .._icons import choose, icon, icon_slot
from .._kit import Kit, S, Style, corners, fr, rule
from .._screen import screen
from .._slots import check_section, describe, image, link, many, text
from . import _visual_rows as visual

KIND = "features"
ABOUT = (
	"Features or services. ledger: ruled rows. index: heading held on the left while the list scrolls. bento: unequal filled tiles, best when "
	"two or more hold a small screen. rows: text and a screen or image, changing sides; 2-4 main features. icons: 4-8 short points with line icons."
)
VARIANTS = ("ledger", "index", "bento", "rows", "icons")
ITEM = {
	"title": text(70, required=True), "body": text(260, required=True), "link": link(), "icon": icon_slot(), "image": image(), "screen": screen(),
	"points": many(text(90), 2, 4, required=False),
}  # fmt: skip
SHOWS = {"icon": ("bento", "icons"), "image": ("bento", "rows"), "screen": ("bento", "rows"), "points": ("rows",)}
FIELDS = {"heading": text(90), "lead": text(260), "items": many(ITEM, 2, 8)}
SLOTS = describe(FIELDS)


def validate(raw, ctx):
	sec = check_section(raw, ctx, KIND, VARIANTS, FIELDS)
	variant, items = sec["variant"], sec.get("items") or []
	for i, item in enumerate(items):
		for slot, where in SHOWS.items():
			if item.get(slot) and variant not in where:
				ctx.error(f"{ctx.path}.items[{i}].{slot}", "unused_slot", f"{variant} does not show {slot}.", fix=f"Use variant {' or '.join(where)}.")
		if variant == "rows" and not (item.get("screen") or item.get("image")):
			ctx.error(f"{ctx.path}.items[{i}].screen", "missing_slot", "rows needs a screen or an image for every item.", fix="Add one or use variant index.")
	if variant == "rows" and len(items) > 4:
		ctx.error(f"{ctx.path}.items", "bad_count", "rows takes 2 to 4 items.", fix="Use variant bento or ledger for more.")
	return sec


def _ledger(k, sec, tag):
	rows = []
	for i, item in enumerate(sec["items"]):
		title = k.heading(f"{i}/title", item["title"], "subheading", tag, width=500, lines=2)
		body = k.box(
			f"{i}/say",
			k.stack("tight"),
			[k.prose(f"{i}/body", item["body"]), k.quiet(f"{i}/link", item.get("link"))],
		)
		row = (
			k.grid(fr(5, 7), fr(5, 7))
			| rule("Top", k.tone["line"])
			| k.gap("row", "paddingTop", "paddingBottom")
			| S(_mobile={"rowGap": "8px"})
		)
		rows.append(k.box(str(i), row, [title, body]))
	return [
		k.intro(sec),
		k.box("list", S(display="flex", flexDirection="column") | rule("Bottom", k.tone["line"]), rows),
	]


def _index(k, sec, tag):
	rows = []
	for i, item in enumerate(sec["items"]):
		first = S() if i == 0 else rule("Top", k.tone["line"]) | k.gap("row", "paddingTop")
		rows.append(
			k.box(str(i), k.stack("tight") | first | k.gap("row", "paddingBottom"), [
				k.text(f"{i}/title", item["title"], "item", tag), k.prose(f"{i}/body", item["body"]), k.quiet(f"{i}/link", item.get("link")),
			])
		)  # fmt: skip
	return [k.aside(sec, k.box("list", S(display="flex", flexDirection="column"), rows))]


def _spans(count: int) -> list[int]:
	"""Tile widths out of 12: pairs alternate 7/5 and 5/7, a leftover tile takes the whole row."""
	spans = [(7, 5, 5, 7)[i % 4] for i in range(count)]
	if count % 2:
		spans[-1] = 12
	return spans


def _bento(k, sec, tag):
	tiles = []
	spans = _spans(len(sec["items"]))
	seen = any(item.get("screen") or item.get("image") for item in sec["items"])
	icons = choose(sec["items"]) if seen or any(item.get("icon") for item in sec["items"]) else [None] * len(spans)
	for i, (item, span) in enumerate(zip(sec["items"], spans, strict=True)):
		filled = i == next((n for n, one in enumerate(sec["items"]) if not (one.get("screen") or one.get("image"))), -1)
		# the page tone may already be ink; keep the first tile the loudest one
		on = (
			k.on("accent" if k.tone_name == "ink" else "ink")
			if filled
			else k.on("paper" if k.tone_name == "surface" else "surface")
		)
		title = on.heading(
			f"{i}/title",
			item["title"],
			"heading" if span >= 7 and filled and not seen else "subheading",
			tag,
			width=560,
			lines=3,
		)
		say = on.box(
			f"{i}/say",
			on.stack("tight"),
			[on.prose(f"{i}/body", item["body"], measure="52ch"), on.quiet(f"{i}/link", item.get("link"))],
		)
		picture = visual.tile_picture(on, i, item)
		mark = icon(on, f"{i}/icon", icons[i], 26) if icons[i] and not picture else None
		if picture:
			title, say = on.box(f"{i}/words", on.stack("tight"), [title, say]), None
		look = S(
			gridColumnEnd=f"span {span}", display="flex", flexDirection="column", justifyContent="space-between", rowGap="40px",
			boxSizing="border-box", minHeight="0px" if span == 12 else "250px", backgroundColor=on.tone["bg"], color=on.tone["fg"],
			paddingTop="32px", paddingBottom="32px", paddingLeft="32px", paddingRight="32px", overflowX="hidden", overflowY="hidden",
			_tablet={"minHeight": "220px"},
			_mobile={"gridColumnEnd": "auto", "minHeight": "0px", "rowGap": "20px", "paddingTop": "24px", "paddingBottom": "24px", "paddingLeft": "22px", "paddingRight": "22px"},
		) | corners(k.design.radius)  # fmt: skip
		if k.family:  # the text belongs to its title, so it stays beside it
			look = look | Style({"justifyContent": "flex-start", "rowGap": "10px", "minHeight": "176px"}, {"minHeight": "150px"}, {"rowGap": "8px"})
		tiles.append(on.box(str(i), look, [mark, *([title, say] if picture or not mark else [on.box(f"{i}/words", on.stack("tight"), [title, say])]), picture], name=item["title"]))
	grid = S(
		display="grid", gridTemplateColumns="repeat(12, minmax(0, 1fr))", columnGap="16px", rowGap="16px",
		_mobile={"gridTemplateColumns": "minmax(0, 1fr)"},
	)  # fmt: skip
	return [k.intro(sec), k.box("list", grid, tiles)]


def compile(sec, ctx):
	k = Kit(sec, ctx)
	tag = "h3" if sec.get("heading") else "h2"
	make = {"ledger": _ledger, "index": _index, "bento": _bento, "rows": visual.rows, "icons": visual.icons}[sec["variant"]]
	return k.section(make(k, sec, tag))
