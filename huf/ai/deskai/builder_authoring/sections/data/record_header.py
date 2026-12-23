"""Opening of a detail page, bound to one record. Carries the h1."""

from .._kit import Kit, S, Style, fr
from .._slots import check_section, describe, link, links, text
from .collection import field

KIND = "record_header"
ABOUT = "Title, meta, summary and picture of the record in the address."
VARIANTS = ("plain", "split")
FIELDS = {"back": link(), "actions": links(2), "note": text(160)}
SLOTS = describe(FIELDS)


def validate(raw, ctx):
	sec = check_section(raw, ctx, KIND, VARIANTS, FIELDS)
	if not ctx.source:
		ctx.error(
			ctx.path, "needs_source", "record_header needs a top-level source with a doctype and fields."
		)
	elif sec["variant"] == "split" and not field(ctx.source, "image"):
		ctx.error(
			f"{ctx.path}.variant", "needs_image", "split needs source.fields.image.", fix="Use variant plain."
		)
	return sec


def _meta(k, source):
	names = field(source, "meta") or []
	names = [names] if isinstance(names, str) else names
	spans = [
		k.node(
			f"meta/{i}",
			"span",
			k.type("body", muted=True),
			html="",
			bind={"innerHTML": f"record.meta_{i}"},
			when=f"record.meta_{i}",
		)
		for i in range(1, len(names) + 1)
	]
	return (
		k.box("meta", S(display="flex", flexWrap="wrap", columnGap="24px", rowGap="4px"), spans)
		if spans
		else None
	)


def compile(sec, ctx):
	k = Kit(sec, ctx)
	source, split = ctx.source, sec["variant"] == "split"
	image = field(source, "image")
	back = k.quiet("back", sec.get("back"), step="small")
	# a record title can be any length, so it starts below the display sizes and may wrap
	title = k.node(
		"title",
		"h1",
		k.display(k.design.sizes["title"] if k.family else (60, 52, 38) if split else (76, 60, 40)) | S(maxWidth="18ch" if not split else "none"),
		html="",
		bind={"innerHTML": "record.title"},
	)
	summary = None
	# record_body prints the same field when the page has one
	elsewhere = any(
		s.get("kind") == "record_body" for s in (getattr(ctx, "page", None) or {}).get("sections") or []
	)
	if field(source, "summary") and not (elsewhere and not field(source, "body")):
		summary = k.node(
			"summary",
			"p",
			k.type("lead", muted=True) | S(maxWidth="56ch", textWrap="pretty"),
			html="",
			bind={"innerHTML": "record.summary"},
			when="record.summary",
		)
	say = [
		title,
		_meta(k, source),
		summary,
		k.actions("actions", sec.get("actions")),
		k.prose("note", sec.get("note"), "small"),
	]
	near = Style(
		*(
			{"paddingTop": k.design.space("block", at), "paddingBottom": k.design.space("block", at)}
			for at in ("desktop", "tablet", "mobile")
		)
	)
	bind = {"src": "record.image", "alt": "record.title"}
	if split:
		photo = k.picture(
			"image",
			None,
			"4 / 5",
			S(_mobile={"aspectRatio": "4 / 3"}),
			bind=bind,
			when="record.image",
			loading="eager",
		)
		grid = k.grid(fr(7, 5), fr(1, 1)) | S(
			alignItems="end", columnGap="72px", _tablet={"columnGap": "32px"}
		)
		body = k.box("grid", grid, [k.box("say", k.stack("stack"), say), photo])
		return k.section([k.box("page", k.stack("stack"), [back, body])], style=near, when="found")
	photo = (
		k.picture(
			"image",
			None,
			"21 / 9",
			S(_mobile={"aspectRatio": "4 / 3"}),
			bind=bind,
			when="record.image",
			loading="eager",
		)
		if image
		else None
	)
	figure = k.box("figure", k.gap("block", "paddingTop"), [photo], when="record.image") if photo else None
	return k.section([k.box("say", k.stack("stack"), [back, *say]), figure], style=near, when="found")
