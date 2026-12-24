"""One sentence that has to land."""

from .._kit import Kit, S, fr, opens_page
from .._slots import check_section, describe, link, text

KIND = "statement"
ABOUT = "One strong sentence or short paragraph, set large. Carries the h1 when the page has no hero or page_header."
VARIANTS = ("large", "margin")
FIELDS = {
	"text": text(320, required=True, about="the sentence"),
	"label": text(40, about="margin note beside it; margin variant only"),
	"body": text(500, about="supporting paragraph"),
	"action": link(),
}
SLOTS = describe(FIELDS)


def validate(raw, ctx):
	sec = check_section(raw, ctx, KIND, VARIANTS, FIELDS)
	if raw.get("label") and sec["variant"] != "margin":
		ctx.error(
			f"{ctx.path}.label",
			"unused_slot",
			"label is only shown by variant margin.",
			fix="Use variant margin.",
		)
	return sec


def compile(sec, ctx):
	k = Kit(sec, ctx)
	margin = sec["variant"] == "margin"
	tag = "h1" if opens_page(sec, ctx) else "h2"
	head = k.heading(
		"text",
		sec["text"],
		"heading" if margin else "title",
		tag,
		width=820 if margin else 1180,
		lines=5 if margin else 4,
	)
	more = [
		k.prose("body", sec.get("body"), "lead" if not margin else "body"),
		k.quiet("action", sec.get("action")),
	]
	if margin:
		label = k.text("label", sec.get("label"), "small", style=S(paddingTop="12px"), muted=True)
		side = k.box("side", S(), [label])
		say = k.box("say", k.stack("gap"), [head, *more])
		return k.section(
			[k.box("grid", k.grid(fr(3, 9), fr(1)) | S(_tablet={"rowGap": "12px"}), [side, say])]
		)
	offset = (
		k.box(
			"more", k.stack() | S(marginLeft="33.333%", maxWidth="620px", _tablet={"marginLeft": "0px"}), more
		)
		if any(more)
		else None
	)
	return k.section([k.box("say", k.stack("block"), [head, offset])])
