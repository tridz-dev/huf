"""Long text: articles, stories, policies."""

from .._copy import blocks, markdown
from .._kit import Kit, S, fr, rule
from .._slots import check_section, describe, many, text

KIND = "rich_text"
ABOUT = "Long text as separately editable blocks. article: a reading column with facts in the margin. columns: heading left, text right."
VARIANTS = ("article", "columns")
FIELDS = {
	"heading": text(90),
	"body": markdown(required=True),
	"aside": many(
		{"label": text(40, required=True), "value": text(120, required=True)}, 1, 6, required=False
	),
}
SLOTS = describe(FIELDS)


def validate(raw, ctx):
	return check_section(raw, ctx, KIND, VARIANTS, FIELDS)


def _aside(k, items):
	rows = []
	for i, item in enumerate(items or []):
		rows.append(k.box(f"aside/{i}", rule("Top", k.tone["line"]) | S(paddingTop="12px", paddingBottom="16px"), [
			k.box(f"aside/{i}/dt", S(), [k.text(f"aside/{i}/label", item["label"], "small", "span", muted=True)], element="dt"),
			k.box(f"aside/{i}/dd", S(marginLeft="0px"), [k.text(f"aside/{i}/value", item["value"], "body", "span")], element="dd"),
		]))  # fmt: skip
	return k.box("aside-list", S(marginTop="0px", marginBottom="0px"), rows, element="dl") if rows else None


def compile(sec, ctx):
	k = Kit(sec, ctx)
	text_blocks = blocks(k, "body", sec["body"])
	facts = _aside(k, sec.get("aside"))
	if sec["variant"] == "columns":
		body = k.box("body", k.stack(), text_blocks)
		if not sec.get("heading"):
			return k.section([body, facts])
		return k.section(
			[
				k.aside(
					sec,
					body,
					extra=[k.box("facts", k.gap("block", "paddingTop"), [facts])] if facts else None,
				)
			]
		)
	head = k.heading("heading", sec.get("heading"), width=760, style=S(paddingBottom="12px"))
	body = k.box("body", k.stack(), [head, *text_blocks])
	# the reading column sits off centre, with the margin used for facts when there are any
	return k.section(
		[
			k.box(
				"grid",
				k.grid(fr(3, 9), fr(1)) | S(columnGap="56px"),
				[k.box("margin", S(paddingTop="6px"), [facts]), body],
			)
		]
	)
