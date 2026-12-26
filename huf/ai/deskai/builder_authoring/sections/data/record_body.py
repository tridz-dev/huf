"""Long text of one record."""

from .._kit import Kit, S, Style, fr
from .._slots import check_section, describe, text
from .collection import field

KIND = "record_body"
ABOUT = "Long text of the record (source.fields.body, else summary) in a reading column."
VARIANTS = ("article",)
FIELDS = {"heading": text(90)}
SLOTS = describe(FIELDS)


def validate(raw, ctx):
	sec = check_section(raw, ctx, KIND, VARIANTS, FIELDS)
	if not ctx.source:
		ctx.error(ctx.path, "needs_source", "record_body needs a top-level source with a doctype and fields.")
	elif not (field(ctx.source, "body") or field(ctx.source, "summary")):
		ctx.error(ctx.path, "needs_body", "record_body needs source.fields.body or source.fields.summary.")
	return sec


def compile(sec, ctx):
	k = Kit(sec, ctx)
	key = "record.body" if field(ctx.source, "body") else "record.summary"
	look = k.type("lead") | S(
		maxWidth="68ch",
		fontSize="19px",
		lineHeight="1.68",
		whiteSpace="pre-line",
		overflowWrap="break-word",
		_tablet={"fontSize": "18px"},
		_mobile={"fontSize": "17px"},
	)
	body = k.node("body", "p", look, html="", bind={"innerHTML": key})
	head = k.text("heading", sec.get("heading"), "item", "h2")
	near = Style(
		*(
			{"paddingTop": k.design.space("gap", at), "paddingBottom": k.design.space("block", at)}
			for at in ("desktop", "tablet", "mobile")
		)
	)
	if head:
		body = k.box("grid", k.grid(fr(3, 9), fr(1)) | S(columnGap="56px"), [head, body])
	return k.section([body], style=near, when="found")
