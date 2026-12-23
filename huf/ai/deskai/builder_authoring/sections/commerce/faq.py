"""Questions and answers with native disclosure, so it works without JavaScript."""

from html import escape

from .._kit import Kit, S, Style, fr, rule
from .._slots import check_section, describe, many, text

KIND = "faq"
ABOUT = "Questions and answers. split: heading left, folding answers right. open: every answer visible in two columns."
VARIANTS = ("split", "open")
FIELDS = {
	"heading": text(90, required=True),
	"lead": text(260),
	"items": many({"question": text(140, required=True), "answer": text(700, required=True)}, 2, 12),
}
SLOTS = describe(FIELDS)


def validate(raw, ctx):
	return check_section(raw, ctx, KIND, VARIANTS, FIELDS)


def _fold(k, i, item):
	# the sign is a CSS quote mark, which lets the open state of the parent change it without a script
	look = k.type("item") | S(
		display="flex", justifyContent="space-between", alignItems="baseline", columnGap="24px", minHeight="44px",
		boxSizing="border-box", paddingTop="20px", paddingBottom="20px", cursor="pointer", listStyleType="none",
	) | Style({"after:content": "open-quote", "after:fontWeight": "400", "after:flexShrink": "0", "hover:color": k.tone["accent"]}) | k.focus()  # fmt: skip
	question = k.node(f"{i}/question", "summary", look, html=escape(item["question"]))
	answer = k.prose(
		f"{i}/answer",
		item["answer"],
		style=S(paddingBottom="28px", paddingRight="48px", _mobile={"paddingRight": "0px"}),
	)
	signs = Style({"quotes": '"+" "+"', "open:quotes": '"\u2212" "\u2212"'})
	return k.box(str(i), rule("Top", k.tone["line"]) | signs, [question, answer], element="details")


def compile(sec, ctx):
	k = Kit(sec, ctx)
	if sec["variant"] == "split":
		rows = [_fold(k, i, item) for i, item in enumerate(sec["items"])]
		return k.section([k.aside(sec, k.box("list", rule("Bottom", k.tone["line"]), rows))])
	made = [
		k.box(
			str(i),
			k.stack("tight"),
			[k.text(f"{i}/question", item["question"], "item", "h3"), k.prose(f"{i}/answer", item["answer"])],
		)
		for i, item in enumerate(sec["items"])
	]
	if k.family and len(made) % 2:  # the last answer takes the whole row instead of leaving half of it empty
		made[-1]["baseStyles"]["gridColumnEnd"] = "span 2"
		made[-1]["mobileStyles"]["gridColumnEnd"] = "auto"
	return k.section(
		[
			k.intro(sec),
			k.box(
				"list",
				k.grid(fr(1, 1), fr(1, 1))
				| S(columnGap="72px", _tablet={"columnGap": "36px"})
				| k.gap("block", "rowGap"),
				made,
			),
		]
	)
