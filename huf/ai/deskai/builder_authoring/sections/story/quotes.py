"""Words from real people. Needs a source, so nothing is invented."""

from .._kit import Kit, S, fr, rule
from .._slots import check_section, describe, many, text

KIND = "quotes"
ABOUT = "Real quotes with a source. single sets the first one very large; pair sets two to four side by side."
VARIANTS = ("single", "pair")
ITEM = {"text": text(420, required=True), "name": text(60, required=True), "role": text(90)}
FIELDS = {
	"heading": text(90),
	"items": many(ITEM, 1, 4),
	"source_note": text(160, required=True, about="where the quotes come from; shown on the page"),
}
SLOTS = describe(FIELDS)


def validate(raw, ctx):
	sec = check_section(raw, ctx, KIND, VARIANTS, FIELDS)
	count = len(sec.get("items") or [])
	if sec["variant"] == "single" and count > 1:
		ctx.error(
			f"{ctx.path}.items",
			"bad_count",
			"single takes one quote.",
			fix="Use variant pair for two to four.",
		)
	if sec["variant"] == "pair" and count < 2:
		ctx.error(
			f"{ctx.path}.items",
			"bad_count",
			"pair takes two to four quotes.",
			fix="Use variant single for one.",
		)
	return sec


def _quote(k, i, item, step, width, look=None):
	quote = k.heading(
		f"{i}/text",
		f"\u201c{item['text']}\u201d",
		step,
		"blockquote",
		width=width,
		lines=6,
		style=S(marginLeft="0px", marginRight="0px", lineHeight="1.18"),
	)
	who = k.box(f"{i}/who", S(display="flex", flexWrap="wrap", columnGap="12px"), [
		k.text(f"{i}/name", item["name"], "body", "span", S(fontWeight=k.design.strong)),
		k.text(f"{i}/role", item.get("role"), "body", "span", muted=True),
	], element="figcaption")  # fmt: skip
	return k.box(
		str(i), k.stack("gap") | S(justifyContent="space-between") | look, [quote, who], element="figure"
	)


def compile(sec, ctx):
	single = sec["variant"] == "single"
	k = Kit(sec, ctx)
	note = k.text("source", sec["source_note"], "small", style=k.gap("block", "paddingTop"), muted=True)
	if single:
		body = _quote(k, 0, sec["items"][0], "title", 1120)
	else:
		rows = [
			_quote(k, i, item, "subheading", 560, rule("Top", k.tone["fg"], "2px") | S(paddingTop="24px"))
			for i, item in enumerate(sec["items"])
		]
		body = k.box(
			"list",
			k.grid(fr(7, 5) if len(rows) == 2 else fr(1, 1), fr(1, 1)) | k.gap("block", "rowGap"),
			rows,
		)
	return k.section([k.intro(sec), body, note], label=None if sec.get("heading") else "Quotes")
