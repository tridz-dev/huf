"""Pictures of real work, places or products."""

from .._kit import Kit, S, fr
from .._slots import check_section, describe, href, image, many, text

KIND = "showcase"
ABOUT = "Pictures with captions. offset: two staggered columns. strip: one row of unequal crops, up to three pictures."
VARIANTS = ("offset", "strip")
ITEM = {"image": image(required=True), "title": text(70), "caption": text(160), "href": href()}
FIELDS = {"heading": text(90), "lead": text(260), "items": many(ITEM, 2, 6)}
SLOTS = describe(FIELDS)


def validate(raw, ctx):
	sec = check_section(raw, ctx, KIND, VARIANTS, FIELDS)
	if sec["variant"] == "strip" and len(sec.get("items") or []) > 3:
		ctx.error(
			f"{ctx.path}.items",
			"bad_count",
			"strip takes 2 or 3 pictures.",
			fix="Use variant offset for more.",
		)
	for i, item in enumerate(sec.get("items") or []):
		if item.get("href") and not item.get("title"):
			ctx.error(f"{ctx.path}.items[{i}].title", "missing_slot", "a linked picture needs a title.")
	return sec


def _figure(k, i, item, tag, ratio, style=None):
	title = item.get("title")
	mobile = S(_mobile={"aspectRatio": "4 / 3"})
	caption = None
	if title and item.get("href"):
		name = k.quiet(f"{i}/title", {"label": title, "href": item["href"]}, step="item")
	else:
		name = k.text(f"{i}/title", title, "item", tag)
	if title or item.get("caption"):
		caption = k.box(f"{i}/caption", k.stack("tight") | S(rowGap="2px", paddingTop="16px"), [
			name, k.prose(f"{i}/text", item.get("caption"), "small"),
		], element="figcaption")  # fmt: skip
	return k.box(
		str(i),
		S(minWidth="0px") | style,
		[k.picture(f"{i}/image", item["image"], ratio, mobile), caption],
		element="figure",
	)


def compile(sec, ctx):
	k = Kit(sec, ctx)
	tag = "h3" if sec.get("heading") else "h2"
	items = sec["items"]
	if sec["variant"] == "strip":
		shares = (6, 4, 3)[: len(items)]
		made = [_figure(k, i, item, tag, "auto", None) for i, item in enumerate(items)]
		for figure in made:
			figure["children"][0]["baseStyles"] |= {"height": "440px"}
			figure["children"][0]["tabletStyles"] |= {"height": "300px"}
			figure["children"][0]["mobileStyles"] |= {"height": "auto"}
		return k.section([k.intro(sec), k.box("list", k.grid(fr(*shares)), made)])
	left, right = [], []
	for i, item in enumerate(items):
		# an odd picture goes to the narrow column, so neither column ends in a hole
		column = right if i % 2 or (i == len(items) - 1 and i) else left
		ratios = ("4 / 3", "1 / 1", "4 / 5") if column is right else ("4 / 5", "4 / 3")
		column.append(_figure(k, i, item, tag, ratios[len(column) % len(ratios)]))
	columns = [
		k.box("left", k.stack("block"), left),
		k.box(
			"right",
			k.stack("block")
			| S(paddingTop="120px", _tablet={"paddingTop": "64px"}, _mobile={"paddingTop": "0px"}),
			right,
		),
	]
	return k.section(
		[
			k.intro(sec),
			k.box(
				"list",
				k.grid(fr(7, 5), fr(1, 1))
				| S(columnGap="56px", _tablet={"columnGap": "28px"}, _mobile={"rowGap": "36px"}),
				columns,
			),
		]
	)
