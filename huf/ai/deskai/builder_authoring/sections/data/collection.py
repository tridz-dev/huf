"""A list of records. Bound to the list keys of the page data script."""

from .._kit import Kit, S, Style, corners, fr, rule
from .._slots import COUNT, check_count, check_section, describe, flag, group, link, number, text
from ..family import lists

KIND = "collection"
ABOUT = "List of records from source. rows: a ruled index, best without pictures. grid: cards. feature_first: the first record is large."
VARIANTS = ("rows", "grid", "feature_first")
EMPTY = {"heading": text(90, required=True), "body": text(240), "action": link()}
FIELDS = {
	"heading": text(90),
	"lead": text(260),
	"empty": group(EMPTY),
	"columns": number(2, 4, "cards side by side on a desktop; grid and feature_first only"),
	"status": flag("set the last meta field at the foot of each card, for a state such as availability"),
	**COUNT,
}
SLOTS = describe(FIELDS)
DEFAULT_EMPTY = {
	"heading": "Nothing here yet",
	"body": "New entries appear on this page as soon as they are published.",
}


def validate(raw, ctx):
	sec = check_section(raw, ctx, KIND, VARIANTS, FIELDS)
	if not ctx.source:
		ctx.error(ctx.path, "needs_source", "collection needs a top-level source with a doctype and fields.")
	elif sec["variant"] == "feature_first" and not field(ctx.source, "image"):
		ctx.error(
			f"{ctx.path}.variant",
			"needs_image",
			"feature_first needs source.fields.image.",
			fix="Use variant rows.",
		)
	elif sec["variant"] == "rows" and sec.get("columns"):
		ctx.error(f"{ctx.path}.columns", "unused_slot", "rows has no columns.", fix="Use variant grid.")
	if ctx.source:
		check_count(sec, ctx)
	sec["empty"] = sec.get("empty") or dict(DEFAULT_EMPTY)
	return sec


def field(source, name):
	return ((source or {}).get("fields") or {}).get(name)


def linked(source) -> bool:
	return bool((source or {}).get("detail_route"))


def _names(source) -> list[str]:
	names = field(source, "meta") or []
	return [names] if isinstance(names, str) else list(names)


def _status_at(k, source) -> int:
	"""Number of the meta field shown as the state of a card, or 0."""
	names = _names(source)
	if not names:
		return 0
	kind = (source.get("types") or {}).get(names[-1])
	return len(names) if k.sec.get("status", kind in ("Select", "Check")) else 0


def _status(k, at):
	if not at:
		return None
	if k.family:
		return lists.status(k, at, S(marginTop="auto", paddingTop="10px"))
	look = k.type("small") | S(fontWeight=k.design.strong, marginTop="auto", paddingTop="8px")
	return k.node("item/status", "p", look, html="", bind={"innerHTML": f"meta_{at}"}, when=f"meta_{at}")


def _meta(k, source, joined=False, skip=0):
	"""One span per meta field, each hidden when the record has no value."""
	names = _names(source)
	spans = [
		k.node(
			f"item/meta/{i}",
			"span",
			k.type("small", muted=True),
			html="",
			bind={"innerHTML": f"meta_{i}"},
			when=f"meta_{i}",
		)
		for i in range(1, len(names) + 1)
		if i != skip
	]
	if not spans:
		return None
	look = (
		S(display="flex", flexWrap="wrap", columnGap="18px", rowGap="2px")
		if joined
		else S(
			display="flex",
			flexDirection="column",
			rowGap="2px",
			_mobile={"flexDirection": "row", "flexWrap": "wrap", "columnGap": "18px"},
		)
	)
	return k.box("item/meta", look, spans)


def _title(k, tag, look):
	return k.node("item/title", tag, look, html="", bind={"innerHTML": "title"})


def _summary(k, source, step="body"):
	if not field(source, "summary"):
		return None
	clamp = {
		"display": "-webkit-box",
		"WebkitLineClamp": "3",
		"WebkitBoxOrient": "vertical",
		"overflowX": "hidden",
		"overflowY": "hidden",
	}
	look = k.type(step, muted=True) | Style(clamp) | S(maxWidth="60ch")
	return k.node("item/summary", "p", look, html="", bind={"innerHTML": "summary"}, when="summary")


def _item(k, source, look, children):
	"""The repeated block: one link around the whole record when there is a detail page."""
	base = S(color=k.tone["fg"], boxSizing="border-box", minWidth="0px") | look
	if not linked(source):
		return k.box("item", base, children, element="article")
	hover = (
		Style({"hover:backgroundColor": k.tone["line"]})
		if k.sec["variant"] == "rows"
		else Style({"hover:opacity": "0.82"})
	)
	base = (
		base
		| S(
			textDecorationLine="none",
			transitionProperty="background-color, opacity",
			transitionDuration="160ms",
		)
		| hover
		| k.focus()
	)
	return k.node("item", "a", base, children, attrs={"href": "/"}, bind={"href": "url"})


def _photo(k, ratio, style=None):
	look = (
		S(width="100%", aspectRatio=ratio, objectFit="cover", display="block")
		| corners(k.design.radius)
		| style
	)
	return k.node(
		"item/image",
		"img",
		look,
		attrs={"src": "", "alt": "", "loading": "lazy"},
		bind={"src": "image"},
		when="image",
	)


def _rows(k, source, tag):
	image = field(source, "image")
	if k.family:
		thumb = _photo(k, "4 / 3") if image else None
		return lists.rows(k, source, tag, lists.row_title(k, tag), _summary(k, source), thumb, _item)
	title = _title(k, tag, k.display((34, 30, 25)))
	say = k.box("item/say", k.stack("tight") | S(rowGap="8px"), [title, _summary(k, source)])
	meta = _meta(k, source)
	thumb = (
		k.box(
			"item/thumb",
			S(
				backgroundColor=k.tone["line"],
				width="100%",
				aspectRatio="4 / 3",
				overflowX="hidden",
				overflowY="hidden",
			)
			| corners(k.design.radius),
			[_photo(k, "4 / 3")],
		)
		if image
		else None
	)
	shares = [2] * bool(image) + [8 if meta else 10] + [4] * bool(meta)
	look = (
		k.grid(fr(*shares), fr(*shares), fr(1, 2) if image else fr(1))
		| rule("Top", k.tone["line"])
		| k.gap("row", "paddingTop", "paddingBottom")
	)
	look = look | S(alignItems="start", _mobile={"rowGap": "8px", "columnGap": "16px"})
	if meta and image:
		meta["mobileStyles"] |= {"gridColumnStart": "2"}
	item = _item(k, source, look, [thumb, say, meta])
	return k.box(
		"list", S(display="flex", flexDirection="column"), [item], repeat=k.key("records"), name="Records"
	)


def _cards(k, source, tag, first: bool):
	image = field(source, "image")
	title = _title(k, tag, k.type("item") | S(textWrap="balance"))
	at = _status_at(k, source)
	say = k.box(
		"item/say",
		k.stack("tight") | S(rowGap="6px", flexGrow="0" if first else "1"),
		[title, _meta(k, source, True, at), _summary(k, source, "small"), _status(k, at)],
	)
	if first:
		photo = _photo(k, "auto", S(position="absolute", top="0px", left="0px", height="100%"))
		frame = S(
			position="relative",
			flexGrow="1",
			minHeight="240px",
			backgroundColor=k.tone["line"],
			overflowX="hidden",
			overflowY="hidden",
		)
		media = k.box("item/media", frame | corners(k.design.radius), [photo])
		look = k.stack() | Style(
			{"first-child:gridColumnEnd": "span 2", "first-child:gridRowEnd": "span 2"},
			{},
			{"first-child:gridColumnEnd": "auto", "first-child:gridRowEnd": "auto"},
		)
	else:
		media = _photo(k, "4 / 3") if image else None
		look = k.stack() if image else k.stack() | rule("Top", k.tone["fg"], "2px") | S(paddingTop="20px")
		if k.family:
			look = k.stack() | lists.card_look(k, not image)
	item = _item(k, source, look | S(rowGap="18px"), [media, say])
	grid = k.grid(fr(*[1] * (k.sec.get("columns") or 3)), fr(1, 1)) | k.gap("block", "rowGap")
	return k.box("list", grid, [item], repeat=k.key("records"), name="Records")


def compile(sec, ctx):
	k = Kit(sec, ctx)
	source = ctx.source
	tag = "h3" if sec.get("heading") else "h2"
	if sec["variant"] == "rows":
		records = _rows(k, source, tag)
	else:
		records = _cards(k, source, tag, sec["variant"] == "feature_first")
	records["visibilityCondition"] = {"key": k.key("has_records"), "comesFrom": "dataScript"}
	empty = sec["empty"]
	nothing = k.box("empty", k.stack() | rule("Top", k.tone["fg"], "2px") | S(paddingTop="28px", alignItems="flex-start"), [
		k.heading("empty/heading", empty["heading"], "subheading", tag, width=700),
		k.prose("empty/body", empty.get("body")), k.button("empty/action", empty.get("action")),
	], when=k.key("no_records"), name="Empty state")  # fmt: skip
	if k.family and sec["variant"] == "rows" and sec.get("heading"):
		return k.section([k.aside(sec, k.box("content", S(minWidth="0px"), [records, nothing]), extra=[k.count(sec)])])
	return k.section(
		[k.intro(sec), k.count(sec, S(paddingBottom="20px")), records, nothing],
		label=None if sec.get("heading") else "List",
	)
