"""Site navigation. Works without JavaScript: phones get a native disclosure."""

from html import escape

from .._kit import Kit, S, Style, rule
from .._slots import check_section, describe, image, link, links, text

KIND = "nav"
ABOUT = "Site header with brand, links and one action."
VARIANTS = ("bar", "centered")
FIELDS = {
	"brand": text(40, required=True, about="site or business name"),
	"logo": image(),
	"home": link(),
	"links": links(6),
	"action": link(),
}
SLOTS = describe(FIELDS)


def validate(raw, ctx):
	return check_section(raw, ctx, KIND, VARIANTS, FIELDS)


def _link(k, path, item):
	look = k.type("small") | S(
		display="inline-flex", alignItems="center", minHeight="44px", fontWeight="500", textDecorationLine="none",
		textUnderlineOffset="6px",
	) | Style({"hover:textDecorationLine": "underline"}) | k.focus()  # fmt: skip
	return k.node(path, "a", look, html=escape(item["label"]), attrs={"href": item["href"]})


def _brand(k, sec):
	href = (sec.get("home") or {}).get("href", "/")
	attrs = {"href": href}
	if sec.get("logo"):
		mark = k.node("logo", "img", S(height="32px", width="auto", display="block"), attrs=dict(sec["logo"]))
		return k.node(
			"brand",
			"a",
			S(display="inline-flex", alignItems="center", minHeight="44px") | k.focus(),
			[mark],
			attrs=attrs,
		)
	# a long name shrinks to stay on one line beside the phone menu, then wraps
	phone = max(16, min(22, int(258 / k.design.measure(sec["brand"]))))
	look = (
		k.display((24, 24, phone))
		| S(display="inline-flex", alignItems="center", minHeight="44px", minWidth="0px")
		| k.focus()
	)
	return k.node("brand", "a", look, html=escape(sec["brand"]), attrs=attrs)


def _menu(k, sec):
	"""Phone menu: every link and the action in a panel under the bar."""
	items = list(sec.get("links") or [])
	rows = [
		k.node(
			f"menu/{i}", "a",
			k.type("item") | S(display="flex", alignItems="center", minHeight="56px", textDecorationLine="none")
			| rule("Bottom", k.tone["line"]) | k.focus(),
			html=escape(item["label"]), attrs={"href": item["href"]},
		)
		for i, item in enumerate(items)
	]  # fmt: skip
	rows.append(k.button("menu/action", sec.get("action"), S(marginTop="20px", width="100%")))
	summary = k.node(
		"menu/toggle", "summary",
		k.type("small") | S(
			display="flex", alignItems="center", justifyContent="flex-end", minHeight="44px", minWidth="64px", flexShrink="0",
			fontWeight=k.design.strong, cursor="pointer", listStyleType="none",
		) | k.focus(),
		html="Menu",
	)  # fmt: skip
	panel = k.box(
		"menu/panel",
		S(
			position="absolute", top="100%", left="0px", right="0px", zIndex="20", boxSizing="border-box",
			display="flex", flexDirection="column", backgroundColor=k.tone["bg"], boxShadow="0 24px 32px -20px rgba(0,0,0,0.35)",
			paddingTop="4px", paddingBottom="28px", paddingLeft="20px", paddingRight="20px",
		),
		rows,
	)  # fmt: skip
	return k.box(
		"menu",
		S(display="none", _mobile={"display": "block"}),
		[summary, panel],
		element="details",
		name="Menu",
	)


def compile(sec, ctx):
	k = Kit(sec, ctx)
	items = [_link(k, f"links/{i}", item) for i, item in enumerate(sec.get("links") or [])]
	centered = sec["variant"] == "centered"
	hide = {"display": "none"}
	row = S(display="flex", alignItems="center", columnGap="32px", _tablet={"columnGap": "22px"})
	nav = (
		k.box("links", row | S(_mobile=hide), items, element="nav", custom={"aria-label": "Main"})
		if items
		else None
	)
	action = sec.get("action")
	small = S(minHeight="44px", fontSize="15px", paddingLeft="20px", paddingRight="20px", _mobile=hide)
	if k.family:  # an outline here, so the solid button of the opening stays the only one on the first screen
		for edge in ("Top", "Right", "Bottom", "Left"):
			small = small | rule(edge, k.tone["fg"])
		small = small | S(backgroundColor=k.tone["bg"], color=k.tone["fg"])
	button = k.button("action", action, small)
	menu = _menu(k, sec) if items or action else None
	if centered:
		bar = S(
			display="grid", gridTemplateColumns="minmax(0, 1fr) auto minmax(0, 1fr)", alignItems="center", columnGap="24px",
			_mobile={"gridTemplateColumns": "minmax(0, 1fr) auto"},
		)  # fmt: skip
		end = k.box("end", S(display="flex", justifyContent="flex-end", _mobile=hide), [button])
		start = nav or k.box("links", S(_mobile=hide), [])
		children = [start, _brand(k, sec), end, menu]
	else:
		bar = S(display="flex", alignItems="center", justifyContent="space-between", columnGap="32px")
		end = k.box("end", row | S(_mobile=hide), [nav, button]) if nav or button else None
		name = _brand(k, sec)
		if k.family:  # the wrapper names the heading face for the Builder editor, which cannot read a fallback stack
			name = k.box("mark", S(fontFamily=k.design.face("heading"), fontWeight=k.design.weight, minWidth="0px"), [name])
		children = [name, end, menu]
	tight = Style(
		{"paddingTop": "18px", "paddingBottom": "18px", "zIndex": "10"},
		{"paddingTop": "16px", "paddingBottom": "16px"},
		{"paddingTop": "10px", "paddingBottom": "10px"},
	)
	return k.section(children, element="header", style=tight, inner=bar)
