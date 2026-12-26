"""Page opening for landing pages. Carries the h1."""

from .._kit import Kit, S, Style, fr, rule
from .._slots import COUNT, check_count, check_section, describe, group, image, links, many, text
from ..family import opening

KIND = "hero"
ABOUT = "Landing page opening with the h1. type_led needs no picture; full_bleed needs one; split takes a picture or points."
VARIANTS = ("type_led", "split", "full_bleed")
POINT = {"title": text(60, required=True), "body": text(140)}
FIGURE = {"value": text(20, required=True, about="as it should read"), "label": text(60, required=True)}
FIELDS = {
	"heading": text(110, required=True, about="the offer in plain words"),
	"lead": text(260, about="who it is for and what they get"),
	"kicker": text(50, about="place, date or category; only when it carries information"),
	"actions": links(2),
	"image": image(),
	"points": many(POINT, 2, 4, required=False),
	"figure": group(FIGURE, about="one real figure, such as the lowest price; "),
	**COUNT,
}
SLOTS = describe(FIELDS)


def validate(raw, ctx):
	sec = check_section(raw, ctx, KIND, VARIANTS, FIELDS)
	check_count(sec, ctx)
	if sec["variant"] == "full_bleed" and not raw.get("image"):
		ctx.error(
			f"{ctx.path}.image",
			"missing_slot",
			"full_bleed needs an image.",
			fix="Add image or use variant type_led.",
		)
	if sec["variant"] == "split" and not any(raw.get(slot) for slot in ("image", "points", "figure", "count_label")):
		ctx.error(
			f"{ctx.path}.image",
			"missing_slot",
			"split needs an image, 2-4 points, a figure or a count_label.",
			fix="Add one or use variant type_led.",
		)
	return sec


def _kicker(k, sec, **style):
	return (
		k.text("kicker", sec.get("kicker"), "small", style=S(**style), colour=k.tone["accent"])
		if sec.get("kicker")
		else None
	)


def _points(k, points, *, across=False):
	"""Ruled list of facts; across the page or down one column."""
	made = []
	for i, point in enumerate(points):
		title = k.text(f"points/{i}/title", point["title"], "item", "h2")
		body = k.prose(f"points/{i}/body", point.get("body"), "body", "40ch")
		line = rule("Top", k.tone["fg"] if across else k.tone["line"]) | S(
			paddingTop="18px", paddingBottom="0px" if across else "22px"
		)
		made.append(k.box(f"points/{i}", k.stack("tight") | S(rowGap="6px") | line, [title, body]))
	if across:
		n = len(made)
		return k.box("points", k.grid(fr(*[1] * n), fr(1, 1) if n != 3 else fr(1, 1, 1)), made)
	return k.box("points", S(display="flex", flexDirection="column"), made)


def _type_led(k, sec):
	head = k.heading(
		"heading", sec["heading"], "poster", "h1", width=1200, lines=2 if sec.get("image") else 3
	)
	lead = k.prose("lead", sec.get("lead"), "lead", "46ch", muted=False)
	actions = k.actions("actions", sec.get("actions"))
	count = k.count(sec)
	left = k.box("left", S(), [actions])
	row = k.box(
		"row",
		k.grid(fr(5, 7), fr(1)) | k.gap("block", "paddingTop") | S(alignItems="start", rowGap="28px"),
		[k.box("say", k.stack("tight"), [lead, count]), left] if lead or count else [left],
	)
	children = [_kicker(k, sec, paddingBottom="24px"), head, row if lead or actions or count else None]
	if sec.get("image"):
		picture = k.picture(
			"image", sec["image"], "21 / 9", S(_mobile={"aspectRatio": "4 / 3"}), loading="eager"
		)
		children.append(k.box("figure", k.gap("block", "paddingTop"), [picture]))
	if sec.get("points"):
		children.append(
			k.box("facts", k.gap("block", "paddingTop"), [_points(k, sec["points"], across=True)])
		)
	return k.section(children)


def _split(k, sec):
	head = k.heading("heading", sec["heading"], "display", "h1", width=690, lines=4)
	say = k.box(
		"say",
		k.stack("gap") | S(justifyContent="center"),
		[
			_kicker(k, sec), head, k.prose("lead", sec.get("lead"), "lead", "44ch"), k.count(sec),
			k.actions("actions", sec.get("actions"), S(paddingTop="8px")),
		],
	)  # fmt: skip
	if sec.get("image"):
		side = k.picture(
			"image",
			sec["image"],
			"4 / 5",
			S(_tablet={"aspectRatio": "16 / 10"}, _mobile={"aspectRatio": "4 / 3"}),
			loading="eager",
		)
	else:
		side = k.box(
			"side",
			S(display="flex", flexDirection="column", justifyContent="flex-end"),
			[_points(k, sec["points"])],
		)
	return k.section(
		[k.box("grid", k.grid(fr(7, 5), fr(1)) | S(columnGap="72px", alignItems="stretch"), [say, side])]
	)


def _full_bleed(k, sec):
	"""Photo to all edges; the scrim keeps white text readable whatever the picture."""
	white = "#FFFFFF"
	k.tone = {
		**k.tone,
		"bg": "#101010",
		"fg": white,
		"muted": "#EDEDED",
		"accent": white,
		"button": white,
		"on_button": "#101010",
	}
	fill = {
		"position": "absolute",
		"top": "0px",
		"right": "0px",
		"bottom": "0px",
		"left": "0px",
		"width": "100%",
		"height": "100%",
	}
	photo = k.node(
		"image", "img", Style({**fill, "objectFit": "cover"}),
		attrs={"src": sec["image"]["src"], "alt": sec["image"]["alt"], "loading": "eager"},
	)  # fmt: skip
	scrim = k.box(
		"scrim",
		Style(
			{
				**fill,
				"backgroundImage": "linear-gradient(180deg, rgba(0,0,0,0.30) 0%, rgba(0,0,0,0.55) 45%, rgba(0,0,0,0.82) 100%)",
			}
		),
	)
	say = k.box("say", k.stack("gap") | S(position="relative", zIndex="1"), [
		_kicker(k, sec), k.heading("heading", sec["heading"], "display", "h1", width=1080, lines=2),
		k.box("row", S(display="flex", flexWrap="wrap", justifyContent="space-between", alignItems="flex-end", columnGap="64px", rowGap="24px"), [
			k.box("words", k.stack("tight"), [
				k.prose("lead", sec.get("lead"), "lead", "48ch"), k.count(sec), _figure(k, sec) if k.family else None,
			]), k.actions("actions", sec.get("actions")),
		]),
	])  # fmt: skip
	block = k.section(
		[say],
		style=S(
			minHeight="86vh",
			justifyContent="flex-end",
			overflowX="hidden",
			overflowY="hidden",
			_mobile={"minHeight": "78vh"},
		),
	)
	block["children"] = [photo, scrim, *block["children"]]
	return block


def _figure(k, sec):
	figure = sec.get("figure")
	return k.text("figure", f"{figure['value']} {figure['label']}", "body", style=S(fontWeight=k.design.strong)) if figure else None


def compile(sec, ctx):
	k = Kit(sec, ctx)
	if k.family and sec["variant"] != "full_bleed":
		return opening.hero(k, sec)
	if sec.get("figure"):  # without a family a figure is shown as the first point
		first = {"title": sec["figure"]["value"], "body": sec["figure"]["label"]}
		sec = {**sec, "points": [first, *(sec.get("points") or [])]}
	if sec["variant"] == "split" and not (sec.get("image") or sec.get("points")):
		return _type_led(k, sec)
	return {"type_led": _type_led, "split": _split, "full_bleed": _full_bleed}[sec["variant"]](k, sec)
