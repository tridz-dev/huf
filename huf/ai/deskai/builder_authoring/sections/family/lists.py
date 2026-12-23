"""Lists that are read across: a name on the left edge, its figure on the right edge, in the same column all the way down."""

from html import escape

from .._kit import Kit, S, Style, corners, fr, rule

FIGURES = ("Currency", "Float", "Int", "Percent", "Rating", "Duration")
STATES = ("Select", "Check")
TABULAR = {"fontVariantNumeric": "tabular-nums"}


def _end_field(source: dict) -> tuple[int, bool]:
	"""(number of the meta field that ends a row, whether it is a figure)."""
	names = ((source or {}).get("fields") or {}).get("meta") or []
	kinds = (source or {}).get("types") or {}
	last = names[-1] if names else None
	return len(names), kinds.get(last) in FIGURES


def status(k: Kit, number: int, style: Style | None = None) -> dict:
	"""A state as a dot and a word. The dot has one colour: what a word means is not ours to guess."""
	dot = k.box("item/dot", S(width="8px", height="8px", flexShrink="0", backgroundColor=k.tone["accent"]) | corners("999px"), custom={"aria-hidden": "true"})
	word = k.node("item/state", "span", k.type("small") | S(fontWeight=k.design.strong), html="", bind={"innerHTML": f"meta_{number}"})
	row = S(display="flex", alignItems="center", columnGap="8px") | style
	return k.box("item/status", row, [dot, word], when=f"meta_{number}")


def _bound(k: Kit, path: str, key: str, look: Style) -> dict:
	return k.node(path, "span", look, html="", bind={"innerHTML": key}, when=key)


def rows(k: Kit, source: dict, tag: str, title: dict, summary: dict | None, thumb: dict | None, wrap) -> dict:
	"""Records as rows. The last meta field ends the row; a price or another figure is set right and in even digits."""
	end, figure = _end_field(source)
	small = k.type("small", muted=True)
	others = [_bound(k, f"item/meta/{i}", f"meta_{i}", small) for i in range(1, end)]
	side = k.box("item/more", S(
		display="flex", flexDirection="column", rowGap="2px", textAlign="right" if figure else "left", paddingTop="3px",
		_mobile={"flexDirection": "row", "flexWrap": "wrap", "columnGap": "16px", "gridColumnStart": "1", "gridRowStart": "2", "textAlign": "left", "paddingTop": "0px"},
	), others) if others else None  # fmt: skip
	say = k.box("item/say", S(display="flex", flexDirection="column", rowGap="4px", minWidth="0px"), [title, summary])
	last = None
	if end:
		strong = k.type("item" if figure else "body") | S(
			fontWeight=k.design.strong, whiteSpace="nowrap" if figure else "normal", textAlign="right" if figure else "left", **TABULAR
		)
		state = (source.get("types") or {}).get(source["fields"]["meta"][-1]) in STATES
		last = status(k, end) if state else _bound(k, f"item/meta/{end}", f"meta_{end}", strong)
	tail = [part for part in (side, last) if part]
	widths = ["132px"] if thumb else []
	widths += ["minmax(0, 1fr)"]
	widths += ["150px" if figure else "200px"] if side else []
	widths += ["132px" if figure else "170px"] if last else []
	phone = "minmax(0, 1fr) auto" if last and figure else "minmax(0, 1fr)"
	if thumb:
		phone = "88px minmax(0, 1fr)"
		for part in tail:
			part["mobileStyles"] |= {"gridColumnStart": "2", "gridRowStart": "auto", "textAlign": "left"}
	look = (
		S(
			display="grid", gridTemplateColumns=" ".join(widths), columnGap="24px", alignItems="start",
			_tablet={"columnGap": "16px"}, _mobile={"gridTemplateColumns": phone, "columnGap": "16px", "rowGap": "4px"},
		)
		| rule("Top", k.tone["line"])
		| k.gap("row", "paddingTop", "paddingBottom")
	)  # fmt: skip
	item = wrap(k, source, look, [thumb, say, *tail])
	return k.box(
		"list", S(display="flex", flexDirection="column") | rule("Bottom", k.tone["line"]), [item], repeat=k.key("records"), name="Records"
	)


def row_title(k: Kit, tag: str) -> dict:
	return k.node("item/title", tag, k.type("item") | S(textWrap="balance"), html="", bind={"innerHTML": "title"})


def card_look(k: Kit, plain: bool) -> Style:
	"""The box of a record card follows the family: a rule, a soft fill or a frame."""
	kind = k.family.panel
	if kind in ("rule", "fill"):
		return (rule("Top", k.tone["fg"] if kind == "fill" else k.tone["line"], "2px" if kind == "fill" else "1px") | S(paddingTop="18px")) if plain else S()
	ground = k.on("paper" if k.tone_name != "paper" else "surface").tone["bg"] if kind == "card" else k.tone["bg"]
	pad = "22px" if plain else "16px"
	look = S(backgroundColor=ground, paddingTop=pad, paddingBottom="22px", paddingLeft=pad, paddingRight=pad) | corners(k.design.radius)
	if kind == "frame":
		for edge in ("Top", "Right", "Bottom", "Left"):
			look = look | rule(edge, k.tone["line"])
	return look


def prices(k: Kit, sec: dict, tag: str, includes) -> dict:
	"""Rates as a price list: what it is on the left, what it costs on the right edge."""
	made = []
	for i, tier in enumerate(sec["tiers"]):
		say = k.box(f"{i}/say", S(display="flex", flexDirection="column", rowGap="6px", minWidth="0px"), [
			k.text(f"{i}/name", tier["name"], "item", tag), k.prose(f"{i}/summary", tier.get("summary"), measure="48ch"),
			includes(k, i, tier, S(paddingTop="8px", maxWidth="48ch")), k.quiet(f"{i}/action", tier.get("action")),
		])  # fmt: skip
		amount = k.node(
			f"{i}/price", "span",
			k.display(k.design.sizes["subheading"]) | S(lineHeight="1.1", whiteSpace="nowrap", **TABULAR), html=escape(tier["price"]),
		)  # fmt: skip
		period = k.text(f"{i}/period", tier.get("period"), "small", "span", muted=True)
		price = k.box(f"{i}/amount", S(display="flex", flexDirection="column", alignItems="flex-end", rowGap="2px", textAlign="right"), [amount, period])
		look = (
			S(display="grid", gridTemplateColumns="minmax(0, 1fr) auto", columnGap="32px", alignItems="start", _mobile={"columnGap": "20px"})
			| rule("Top", k.tone["line"])
			| k.gap("row", "paddingTop", "paddingBottom")
		)
		made.append(k.box(str(i), look, [say, price]))
	return k.box("tiers", S(display="flex", flexDirection="column") | rule("Bottom", k.tone["line"]), made)


def even(count: int) -> str:
	return fr(*[1] * count)
