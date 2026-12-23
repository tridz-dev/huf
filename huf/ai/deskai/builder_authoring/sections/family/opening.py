"""First screens: message, support, one action and one anchor held together in a single section."""

from html import escape

from .._kit import Kit, S, Style, corners, fr, rule


def hero(k: Kit, sec: dict) -> dict:
	side = _anchor(k, sec)
	wide = side is None
	text = sec["heading"]
	say = k.box("say", S(display="flex", flexDirection="column", alignItems="flex-start", minWidth="0px"), [
		_kicker(k, sec),
		k.heading("heading", text, "poster", "h1", width=1000 if wide else 660, lines=2 if wide else 3),
		k.prose("lead", sec.get("lead"), "lead", "46ch", style=S(paddingTop="20px", _mobile={"paddingTop": "14px"})),
		_actions(k, sec),
	])  # fmt: skip
	if wide:  # nothing to show beside it: a short opening, so the page starts early
		return k.section([say], style=_padding(k, 0.75))
	shares = fr(1, 1) if sec.get("image") else fr(7, 5)
	grid = k.grid(shares, fr(1)) | S(
		columnGap="72px", rowGap="40px", alignItems="center", _tablet={"columnGap": "40px"}, _mobile={"rowGap": "32px"},
	)  # fmt: skip
	return k.section([k.box("grid", grid, [say, side])])


def page_header(k: Kit, sec: dict) -> dict:
	"""Title, support, count and action as one block at reading distance from each other."""
	say = k.box("say", S(display="flex", flexDirection="column", alignItems="flex-start"), [
		k.heading("heading", sec["heading"], "title", "h1", width=900, lines=3),
		k.prose("lead", sec.get("lead"), "lead", "52ch", style=S(paddingTop="16px", _mobile={"paddingTop": "12px"})),
		k.count(sec, S(paddingTop="16px", color=k.tone["accent"])), _actions(k, sec),
	])  # fmt: skip
	d = k.design
	near = Style(*({"paddingBottom": f"{round(d.section[i] * 0.55)}px"} for i in range(3)))
	return k.section([say], style=near if k.tone_name == "paper" else _padding(k, 0.7))


def _padding(k: Kit, share: float) -> Style:
	return Style(*({side: f"{round(size * share)}px" for side in ("paddingTop", "paddingBottom")} for size in k.design.section))


def _kicker(k: Kit, sec: dict) -> dict | None:
	step = "label" if k.family.panel == "frame" else "small"
	return k.text("kicker", sec.get("kicker"), step, colour=k.tone["accent"], style=S(fontWeight=k.design.strong, paddingBottom="14px"))


def _actions(k: Kit, sec: dict) -> dict | None:
	return k.actions("actions", sec.get("actions"), S(paddingTop="30px", _mobile={"paddingTop": "24px"}))


# ------------------------------------------------------------------------------- the anchor
def _anchor(k: Kit, sec: dict) -> dict | None:
	if sec.get("image"):
		return _picture(k, sec)
	facts, points = _facts(k, sec), sec.get("points") or []
	return _panel(k, sec, facts, points) if facts or points else None


def _picture(k: Kit, sec: dict) -> dict:
	ratio = k.family.image
	photo = k.picture("image", sec["image"], ratio, S(maxHeight="620px", _tablet={"aspectRatio": "16 / 10"}, _mobile={"aspectRatio": "4 / 3"}), loading="eager")
	note = _facts(k, sec)
	if not note:
		return photo
	strip = k.box("strip", S(display="flex", flexWrap="wrap", columnGap="36px", rowGap="12px", paddingTop="20px"), note)
	return k.box("figure", S(minWidth="0px"), [photo, strip])


def _facts(k: Kit, sec: dict) -> list[dict]:
	"""The live number of records and one stated figure."""
	on = _ground(k)
	sizes = k.design.sizes["subheading"]
	made = []
	if sec.get("count_label"):
		key = on.key("count_text")
		look = on.display(sizes) | S(lineHeight="1.08", fontVariantNumeric="tabular-nums")
		made.append(on.node("count", "p", look, html="", bind={"innerHTML": key}, when=key))
	if sec.get("figure"):
		figure = sec["figure"]
		top = k.design.sizes["title"]  # one large figure is what the eye finds first
		value = on.node("figure/value", "p", on.display(top) | S(lineHeight="1.05", fontVariantNumeric="tabular-nums"), html=escape(figure["value"]))
		label = on.text("figure/label", figure["label"], "body", style=S(maxWidth="26ch"), muted=True)
		made.append(on.box("figure/pair", S(display="flex", flexDirection="column", rowGap="6px"), [value, label]))
	return made


def _ground(k: Kit) -> Kit:
	"""The tone a hero panel paints on, so that it stands out from the section around it."""
	kind = k.family.panel
	if kind == "fill":
		return k.on("accent" if k.tone_name != "accent" else "ink")
	if kind in ("card", "frame"):
		return k.on("paper" if k.tone_name != "paper" else "surface")
	return k


def _panel(k: Kit, sec: dict, facts: list[dict], points: list[dict]) -> dict:
	on, kind = _ground(k), k.family.panel
	rows = []
	for i, point in enumerate(points):
		title = on.text(f"points/{i}/title", point["title"], "item", "h2")
		body = on.prose(f"points/{i}/body", point.get("body"), "body", "36ch")
		edge = rule("Top", on.tone["line"]) | S(paddingTop="16px", paddingBottom="16px") if i or facts else S(paddingBottom="16px")
		last = S(paddingBottom="0px") if i == len(points) - 1 else None
		rows.append(on.box(f"points/{i}", S(display="flex", flexDirection="column", rowGap="4px") | edge | last, [title, body]))
	lead = on.box("facts", S(display="flex", flexDirection="column", rowGap="18px", paddingBottom="22px" if rows else "0px"), facts[::-1]) if facts else None
	look = S(display="flex", flexDirection="column", boxSizing="border-box", minWidth="0px", color=on.tone["fg"], width="100%")
	if kind == "rule":
		look = look | rule("Left", on.tone["accent"], "2px") | S(paddingLeft="32px", paddingTop="6px", paddingBottom="6px", _mobile={"paddingLeft": "20px"})
	else:
		pad = {"paddingTop": "32px", "paddingBottom": "32px", "paddingLeft": "34px", "paddingRight": "34px"}
		look = look | Style({**pad, "backgroundColor": on.tone["bg"]}, None, dict.fromkeys(pad, "24px")) | corners(k.design.radius)
		if kind == "frame":
			for side in ("Top", "Right", "Bottom", "Left"):
				look = look | rule(side, on.tone["line"])
	return on.box("panel", look, [lead, *rows], name="Anchor")
