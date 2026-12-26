"""Closing call to action."""

from html import escape

from .._kit import Kit, S, Style, fr
from .._slots import check_section, describe, links, text

KIND = "cta"
ABOUT = "Closing call to action. band is a full colour band; split keeps the action beside the text; line is one very large link."
VARIANTS = ("band", "split", "line")
FIELDS = {
	"heading": text(100, required=True),
	"body": text(240),
	"actions": links(2, required=True),
}
SLOTS = describe(FIELDS)


def validate(raw, ctx):
	return check_section(raw, ctx, KIND, VARIANTS, FIELDS)


def compile(sec, ctx):
	variant = sec["variant"]
	k = Kit(sec, ctx)
	body = k.prose("body", sec.get("body"), "lead", "50ch", muted=variant != "band")
	if variant == "band":
		head = k.heading("heading", sec["heading"], "title", width=1100, lines=2)
		row = S(
			display="flex",
			flexWrap="wrap",
			alignItems="flex-end",
			justifyContent="space-between",
			columnGap="64px",
			rowGap="28px",
		)
		return k.section(
			[
				k.box(
					"say",
					k.stack("gap"),
					[head, k.box("row", row, [body, k.actions("actions", sec["actions"])])],
				)
			]
		)
	if variant == "split":
		say = k.box("say", k.stack(), [k.heading("heading", sec["heading"], width=720), body])
		grid = k.grid(fr(8, 4), fr(1)) | S(alignItems="center")
		return k.section(
			[
				k.box(
					"grid",
					grid,
					[
						say,
						k.actions(
							"actions",
							sec["actions"],
							S(justifyContent="flex-end", _tablet={"justifyContent": "flex-start"}),
						),
					],
				)
			]
		)
	first, *rest = sec["actions"]
	look = k.display(k.design.fit(first["label"], "display", 1200, 2), k.tone["accent"]) | S(
		display="inline-block", textDecorationLine="underline", textDecorationThickness="0.05em", textUnderlineOffset="0.12em",
	) | Style({"hover:color": k.tone["fg"]}) | k.focus()  # fmt: skip
	big = k.node("actions/0", "a", look, html=escape(first["label"]), attrs={"href": first["href"]})
	more = [k.quiet(f"actions/{i}", link) for i, link in enumerate(rest, 1)]
	head = k.text("heading", sec["heading"], "lead", "h2", S(fontWeight=k.design.strong))
	return k.section([k.box("say", k.stack("gap") | S(alignItems="flex-start"), [head, big, body, *more])])
