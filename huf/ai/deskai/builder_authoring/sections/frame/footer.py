"""Site footer. The wordmark variant is a page's signature move: the name set across the full width."""

from html import escape

from .._kit import Kit, S, Style, fr, rule, tone_above
from .._slots import check_section, describe, link, links, many, text

KIND = "footer"
ABOUT = (
	"Site footer. wordmark sets the brand name across the full width; use it as the page's one big gesture."
)
VARIANTS = ("columns", "wordmark", "line")
FIELDS = {
	"brand": text(40, required=True, about="site or business name"),
	"note": text(200, about="one plain sentence about the business"),
	"columns": many(
		{"title": text(30, required=True), "links": links(6, required=True)}, 1, 4, required=False
	),
	"links": links(6),
	"action": link(),
	"legal": text(140, about="copyright or registration line"),
}
SLOTS = describe(FIELDS)


def validate(raw, ctx):
	return check_section(raw, ctx, KIND, VARIANTS, FIELDS)


PHONE_WORD = 18  # characters of small text that fit half a phone screen, next to another column


def _phone(labels, columns=2):
	"""Columns on a phone. A long word such as an email address gets the full width instead of running out of its column."""
	longest = max((len(word) for label in labels for word in label.split()), default=0)
	return fr(1) if longest > PHONE_WORD else fr(*[1] * columns)


def _link(k, path, item):
	look = k.type("small") | S(
		maxWidth="100%", overflowWrap="anywhere",
		display="inline-flex", alignItems="center", minHeight="44px", textDecorationLine="none", textUnderlineOffset="5px"
	) | Style({"hover:textDecorationLine": "underline"}) | k.focus()  # fmt: skip
	return k.node(path, "a", look, html=escape(item["label"]), attrs={"href": item["href"]})


def _columns(k, sec):
	groups = sec.get("columns") or []
	made = []
	for i, group in enumerate(groups):
		title = k.text(f"col{i}/title", group["title"], "small", "h2", S(paddingBottom="6px"), muted=True)
		items = [_link(k, f"col{i}/{j}", item) for j, item in enumerate(group["links"])]
		made.append(
			k.box(
				f"col{i}", S(display="flex", flexDirection="column", alignItems="flex-start"), [title, *items]
			)
		)
	if not made:
		return None
	return k.box(
		"nav",
		k.grid(fr(*[1] * len(made)), None, _phone(item["label"] for group in groups for item in group["links"])),
		made,
		element="nav",
		custom={"aria-label": "Footer"},
	)


def _end(k, sec, *, ruled=True):
	items = [_link(k, f"links/{i}", item) for i, item in enumerate(sec.get("links") or [])]
	legal = k.text("legal", sec.get("legal"), "small", muted=True)
	if not items and not legal:
		return None
	row = S(
		display="flex",
		flexWrap="wrap",
		alignItems="center",
		justifyContent="space-between",
		columnGap="32px",
		rowGap="8px",
	)
	if ruled:
		row = row | rule("Top", k.tone["line"]) | S(paddingTop="16px")
	return k.box(
		"end",
		row,
		[
			legal,
			k.box("links", S(display="flex", flexWrap="wrap", columnGap="24px"), items) if items else None,
		],
	)


def _calm(k, sec):
	"""Footer of a page with a style family: who this is, where to go next, and the main action when nothing above asks for it."""
	brand = k.node("brand", "p", k.display(k.design.sizes["item"]), html=escape(sec["brand"]))
	about = k.box("about", k.stack("tight"), [brand, k.prose("note", sec.get("note"), "body", "40ch"), k.button("action", sec.get("action"), S(marginTop="16px"))])
	about["baseStyles"]["alignItems"] = "flex-start"
	nav = _columns(k, sec)
	links = sec.get("links") or []
	if not nav and links:
		half = (len(links) + 1) // 2 if len(links) > 3 else len(links)
		lists = [k.box(f"list{n}", S(display="flex", flexDirection="column"), [_link(k, f"links/{n}/{i}", item) for i, item in enumerate(part)])
			for n, part in enumerate((links[:half], links[half:])) if part]
		nav = k.box("nav", k.grid(fr(*[1] * len(lists)), None, _phone((item["label"] for item in links), len(lists))), lists, element="nav", custom={"aria-label": "Footer"})
	wide = len(sec.get("columns") or []) > 2
	top = k.box("top", k.grid(fr(4, 8) if wide else fr(8, 4), fr(1)), [about, nav]) if nav else about
	legal = k.text("legal", sec.get("legal"), "small", style=rule("Top", k.tone["line"]) | S(paddingTop="18px"), muted=True)
	line = rule("Top", k.tone["line"]) if tone_above(sec, k.ctx) == k.tone_name else S()
	d = k.design
	pad = [round(size * 0.6) for size in d.section]
	style = Style(*({"paddingTop": "0px", "paddingBottom": "28px"} for _ in range(3)))
	inner = line | Style(*({"paddingTop": f"{size}px"} for size in pad)) | S(display="flex", flexDirection="column", rowGap="28px")
	return k.section([top, legal], element="footer", style=style, inner=inner)


def compile(sec, ctx):
	wordmark = sec["variant"] == "wordmark"
	k = Kit(sec, ctx)
	d = k.design
	if k.family and not wordmark:
		return _calm(k, sec)
	if sec["variant"] == "line":
		brand = k.node("brand", "p", k.display((22, 22, 20)), html=escape(sec["brand"]))
		row = S(
			display="flex",
			flexWrap="wrap",
			alignItems="center",
			justifyContent="space-between",
			columnGap="48px",
			rowGap="16px",
		)
		note = k.prose("note", sec.get("note"), "small", "44ch")
		about = k.box("about", k.stack("tight") | S(rowGap="4px"), [brand, note]) if note else brand
		# under a coloured band the edge of the band already separates the footer
		top = S(paddingTop="28px")
		if tone_above(sec, ctx) == k.tone_name:
			top = top | rule("Top", k.tone["line"])
		slim = Style(
			{"paddingTop": "0px", "paddingBottom": "28px"},
			{"paddingTop": "0px", "paddingBottom": "28px"},
			{"paddingTop": "0px", "paddingBottom": "24px"},
		)
		return k.section(
			[k.box("row", row | top, [about, _end(k, sec, ruled=False)])], element="footer", style=slim
		)
	brand = None if wordmark else k.node("brand", "p", k.display((40, 36, 32)), html=escape(sec["brand"]))
	note = k.prose("note", sec.get("note"), "lead" if wordmark else "body", "34ch", muted=not wordmark)
	left = k.box("about", k.stack("tight"), [brand, note]) if brand or note else None
	nav = _columns(k, sec)
	top = (
		k.box(
			"top",
			k.grid(fr(5, 7) if left and nav else fr(1), fr(1)) | k.gap("block", "rowGap", "paddingBottom"),
			[left, nav],
		)
		if left or nav
		else None
	)
	children = [top, k.button("action", sec.get("action")), _end(k, sec)]
	style = Style({"paddingBottom": "28px"}, {"paddingBottom": "28px"}, {"paddingBottom": "24px"})
	if wordmark:
		share = min(26.0, 90 / (d.measure(sec["brand"]) * 1.03))
		big = k.display((200, 120, 60), k.tone["accent"]) | S(
			whiteSpace="nowrap", marginLeft="-0.02em", lineHeight="0.95", paddingTop="24px", width="100%"
		)  # fmt: skip
		for at, scale in ((big.base, 1.0), (big.tablet, 1.0), (big.mobile, 0.98)):
			at["fontSize"] = f"min({share * scale:.2f}vw, {share * 13.8:.0f}px)"
		children.append(
			k.node("wordmark", "p", big, html=escape(sec["brand"]), custom={"aria-hidden": "true"})
		)
		style = style | S(overflowX="hidden", overflowY="hidden")
	return k.section(children, element="footer", style=style)
