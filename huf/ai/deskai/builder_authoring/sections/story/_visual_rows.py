"""Feature layouts that carry something to look at: alternating rows and an icon index."""

from .._grid import columns_for, filled
from .._icons import choose, icon
from .._kit import S, corners, fr, rule
from .._screen import window
from ..product.product_ui import checks


def _picture(k, i, item):
	if item.get("screen"):
		return window(k, f"{i}/screen", item["screen"], "half")
	return k.picture(f"{i}/image", item["image"], "4 / 3")


def rows(k, sec, tag):
	"""Text and picture change sides from row to row; on a phone the text always comes first."""
	made = []
	for i, item in enumerate(sec["items"]):
		say = k.box(f"{i}/say", k.stack(), [
			k.heading(f"{i}/title", item["title"], "heading" if not sec.get("heading") else "subheading", tag, width=440, lines=3),
			k.prose(f"{i}/body", item["body"], "lead" if not sec.get("heading") else "body", "44ch"), checks(k, f"{i}/points", item.get("points")),
			k.quiet(f"{i}/link", item.get("link"), S(alignSelf="flex-start")),
		])  # fmt: skip
		turned = i % 2 == 1
		look = k.grid(fr(7, 5) if turned else fr(5, 7), fr(1)) | S(alignItems="center", columnGap="72px", _tablet={"rowGap": "32px"}, _mobile={"rowGap": "26px"})
		if turned:
			say["baseStyles"]["order"] = "2"
			say["tabletStyles"]["order"] = "0"
		made.append(k.box(str(i), look, [say, k.box(f"{i}/figure", S(minWidth="0px"), [_picture(k, i, item)])], name=item["title"]))
	return [k.intro(sec), k.box("list", S(display="flex", flexDirection="column") | k.gap("section", "rowGap"), made)]


def icons(k, sec, tag):
	"""Open cells under a rule, no boxes; the last row is always full."""
	items = sec["items"]
	count = len(items)
	grid, cells = filled(k, count, columns_for(count), 2, 1)
	made = []
	for i, (item, name) in enumerate(zip(items, choose(items), strict=True)):
		look = k.stack("tight") | rule("Top", k.tone["line"]) | S(paddingTop="24px", _mobile={"display": "grid", "gridTemplateColumns": "36px minmax(0, 1fr)", "columnGap": "14px", "paddingTop": "20px"})
		say = k.box(f"{i}/say", k.stack("tight") | S(rowGap="6px", paddingTop="10px", _mobile={"paddingTop": "0px"}), [
			k.text(f"{i}/title", item["title"], "item", tag), k.prose(f"{i}/body", item["body"], measure="42ch"), k.quiet(f"{i}/link", item.get("link")),
		])  # fmt: skip
		made.append(k.box(str(i), look | cells[i], [icon(k, f"{i}/icon", name, 28), say], name=item["title"]))
	return [k.intro(sec), k.box("list", grid | k.gap("gap", "columnGap") | S(rowGap="40px", _mobile={"rowGap": "24px"}), made)]


def tile_picture(k, i, item):
	"""A cropped screen that runs out of the bottom of a bento tile."""
	if item.get("image"):
		return k.picture(f"{i}/image", item["image"], "16 / 9")
	if not item.get("screen"):
		return None
	flat = "0px" if k.design.radius == "0px" else "10px"
	low = S(borderBottomWidth="0px", marginBottom="-32px", width="auto", _mobile={"marginBottom": "-24px"})
	return window(k, f"{i}/screen", item["screen"], "tile", low | corners(flat) | S(borderBottomLeftRadius="0px", borderBottomRightRadius="0px"))
